"""Local stand-in for Cognito: a signing key on disk and access tokens shaped like Cognito's.

Only used when AUTH_MODE=dev. The key lives in backend/.dev-keys/ (Git-ignored) and is created on
first use. Get a token for a user (their users.cognito_sub) from the repo root:

    python -m backend.app.dev_auth token dev-margaret
    python -m backend.app.dev_auth token dev-clinician --hours 12

Then send it as "Authorization: Bearer <token>", or put it in frontend/.env.local as VITE_DEV_TOKEN.
"""

import argparse
import json
import os
from pathlib import Path
import time
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt

DEV_ISSUER = "http://localhost/movemint-dev-cognito"
DEV_CLIENT_ID = "movemint-dev"
_PRIVATE = "private.pem"


def _private_key(keys_dir):
    keys_dir = Path(keys_dir)
    path = keys_dir / _PRIVATE
    if not path.exists():
        keys_dir.mkdir(parents=True, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        # Exclusive create, so two processes starting at once can't overwrite each other's key.
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "wb") as file:
                file.write(pem)
    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def _kid(public_key):
    numbers = public_key.public_numbers()
    return uuid.uuid5(uuid.NAMESPACE_OID, f"{numbers.n:x}").hex[:16]


def dev_jwks(keys_dir):
    public = _private_key(keys_dir).public_key()
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(public))
    return {"keys": [{**jwk, "kid": _kid(public), "alg": "RS256", "use": "sig"}]}


def issue_token(keys_dir, sub, *, groups=(), seconds=3600, token_use="access", client_id=DEV_CLIENT_ID,
                issuer=DEV_ISSUER, now=None, email=None, email_verified=True):
    """An access token like Cognito's: sub, cognito:groups, client_id, token_use, exp.

    token_use="id" makes an ID token instead: aud (not client_id), email and email_verified.
    """
    key = _private_key(keys_dir)
    issued = int(time.time() if now is None else now)
    claims = {"sub": sub, "iss": issuer, "client_id": client_id, "token_use": token_use,
              "iat": issued, "auth_time": issued, "exp": issued + seconds, "username": sub,
              "jti": uuid.uuid4().hex}
    if token_use == "id":
        claims["aud"] = claims.pop("client_id")
        claims["cognito:username"] = claims.pop("username")
        if email is not None:
            claims["email"], claims["email_verified"] = email, email_verified
    if groups:
        claims["cognito:groups"] = list(groups)
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": _kid(key.public_key())})


def main(argv=None):
    from .config import Settings

    parser = argparse.ArgumentParser(description="Local Cognito stand-in (AUTH_MODE=dev only).")
    commands = parser.add_subparsers(dest="command", required=True)
    token = commands.add_parser("token", help="print an access token for a cognito_sub")
    token.add_argument("sub", help="users.cognito_sub, e.g. dev-margaret (see python -m backend.app.seed)")
    token.add_argument("--hours", type=float, default=12, help="lifetime (default 12)")
    token.add_argument("--group", action="append", default=[], help="cognito:groups entry (repeatable)")
    token.add_argument("--id-email", help="print an ID token with this verified email instead (X-Id-Token, "
                                          "for redeeming an emailed invite)")
    args = parser.parse_args(argv)
    keys_dir = Settings.from_env().dev_keys_dir
    if args.id_email:
        print(issue_token(keys_dir, args.sub, token_use="id", email=args.id_email, seconds=int(args.hours * 3600)))
        return
    print(issue_token(keys_dir, args.sub, groups=args.group, seconds=int(args.hours * 3600)))


if __name__ == "__main__":
    main()
