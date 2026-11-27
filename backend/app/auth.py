"""Check Cognito access tokens without calling Cognito on each request.

The API trusts only the token's signature (Cognito's public keys), issuer, app client, type and
expiry. Who the user is and what role they have come from our users table, looked up by the
token's "sub" (Cognito's user ID). In dev mode the same code checks tokens from the local
stand-in (dev_auth.py), so the only difference is where the keys and issuer come from.
"""

from functools import cached_property
import json
import threading
import urllib.request

import jwt

from .dev_auth import DEV_CLIENT_ID, DEV_ISSUER, dev_jwks

LEEWAY_S = 5


class AuthError(Exception):
    """Token missing, malformed, expired or not ours. code is for the frontend: e.g. 'expired'."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


class TokenVerifier:
    def __init__(self, issuer, client_id, jwks=None, jwks_url=None):
        if jwks is None and jwks_url is None:
            raise ValueError("TokenVerifier needs jwks or jwks_url")
        self.issuer = issuer
        self.client_id = client_id
        self._jwks = jwks
        self._jwks_url = jwks_url
        self._lock = threading.Lock()

    def _keys(self, refresh=False):
        with self._lock:
            if self._jwks is None or (refresh and self._jwks_url):
                with urllib.request.urlopen(self._jwks_url, timeout=5) as response:
                    self._jwks = json.load(response)
            return {key["kid"]: key for key in self._jwks["keys"]}

    def _signing_key(self, kid):
        keys = self._keys()
        if kid not in keys:
            keys = self._keys(refresh=True)  # Cognito rotated its keys
        if kid not in keys:
            raise AuthError("Unknown signing key", "invalid_token")
        return jwt.PyJWK(keys[kid], algorithm="RS256").key

    def verify(self, token):
        """Returns the token's claims, or raises AuthError."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise AuthError("Malformed token", "invalid_token") from None
        if header.get("alg") != "RS256":
            raise AuthError("Unexpected token algorithm", "invalid_token")
        key = self._signing_key(header.get("kid"))
        try:
            claims = jwt.decode(token, key, algorithms=["RS256"], issuer=self.issuer, leeway=LEEWAY_S,
                                options={"require": ["exp", "iss", "sub", "token_use"], "verify_aud": False})
        except jwt.ExpiredSignatureError:
            raise AuthError("Your session has ended. Please sign in again.", "expired") from None
        except jwt.PyJWTError as exc:
            raise AuthError(f"Invalid token: {exc}", "invalid_token") from None
        # Access tokens carry client_id (ID tokens carry aud instead and are not accepted here).
        if claims["token_use"] != "access":
            raise AuthError("Send the access token, not the ID token", "invalid_token")
        if claims.get("client_id") != self.client_id:
            raise AuthError("Token is for a different app", "invalid_token")
        return claims

    def verify_id(self, token, sub):
        """Claims of an ID token for the same person as the access token (sub), or raises AuthError.

        Only used where the API needs the verified email: redeeming an emailed invite (invites.py).
        Access tokens don't carry the email, so the app sends the ID token alongside in X-Id-Token.
        """
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise AuthError("Malformed ID token", "invalid_token") from None
        if header.get("alg") != "RS256":
            raise AuthError("Unexpected token algorithm", "invalid_token")
        key = self._signing_key(header.get("kid"))
        try:
            claims = jwt.decode(token, key, algorithms=["RS256"], issuer=self.issuer, audience=self.client_id,
                                leeway=LEEWAY_S, options={"require": ["exp", "iss", "sub", "aud", "token_use"]})
        except jwt.PyJWTError as exc:
            raise AuthError(f"Invalid ID token: {exc}", "invalid_token") from None
        if claims["token_use"] != "id":
            raise AuthError("Not an ID token", "invalid_token")
        if claims["sub"] != sub:
            raise AuthError("The ID token is for someone else", "invalid_token")
        return claims


class Auth:
    """Builds the verifier for the configured mode on first use."""

    def __init__(self, settings):
        self.settings = settings

    @cached_property
    def verifier(self):
        s = self.settings
        if s.auth_mode == "dev":
            return TokenVerifier(DEV_ISSUER, DEV_CLIENT_ID, jwks=dev_jwks(s.dev_keys_dir))
        missing = [name for name, value in (("COGNITO_REGION", s.cognito_region),
                                            ("COGNITO_USER_POOL_ID", s.cognito_user_pool_id),
                                            ("COGNITO_APP_CLIENT_ID", s.cognito_app_client_id)) if not value]
        if missing:
            raise RuntimeError(f"Sign-in is not configured: set {', '.join(missing)}, "
                               "or AUTH_MODE=dev to use the local stand-in")
        issuer = f"https://cognito-idp.{s.cognito_region}.amazonaws.com/{s.cognito_user_pool_id}"
        if s.cognito_jwks_file:
            return TokenVerifier(issuer, s.cognito_app_client_id,
                                 jwks=json.loads(s.cognito_jwks_file.read_text(encoding="utf-8")))
        return TokenVerifier(issuer, s.cognito_app_client_id, jwks_url=f"{issuer}/.well-known/jwks.json")
