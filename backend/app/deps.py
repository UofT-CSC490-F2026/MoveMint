"""Shared FastAPI dependencies: database session, signed-in user and role checks."""

from http import HTTPStatus

from fastapi import Depends, Request
from sqlalchemy import select

from .auth import AuthError
from .db import make_engine, make_sessionmaker
from .models import ClinicMember, User


class ApiError(Exception):
    """Becomes {"error": message, "code": code, **extra}. message is plain language; code is for the frontend;
    extra holds ids the frontend needs to fix the request (never personal details)."""

    def __init__(self, status, message, code, headers=None, extra=None):
        super().__init__(message)
        self.status, self.message, self.code, self.headers = status, message, code, headers
        self.extra = extra or {}


def get_db(request: Request):
    state = request.app.state
    if state.sessionmaker is None:
        state.sessionmaker = make_sessionmaker(make_engine(state.settings.database_url))
    with state.sessionmaker() as db:
        yield db


def get_claims(request: Request):
    """Claims of a valid access token from "Authorization: Bearer <token>"."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise ApiError(HTTPStatus.UNAUTHORIZED, "Please sign in.", "signed_out",
                       headers={"WWW-Authenticate": "Bearer"})
    try:
        verifier = request.app.state.auth.verifier
    except RuntimeError as exc:
        raise ApiError(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc), "auth_not_configured") from None
    try:
        return verifier.verify(token.strip())
    except AuthError as exc:
        raise ApiError(HTTPStatus.UNAUTHORIZED, str(exc), exc.code,
                       headers={"WWW-Authenticate": 'Bearer error="invalid_token"'}) from None


def get_verified_email(request: Request, claims=Depends(get_claims)):
    """The signed-in person's email, lower-cased, if the app sent their ID token (X-Id-Token) and Cognito
    says the email is verified; else None. Only redeeming an emailed invite needs it."""
    token = request.headers.get("x-id-token", "").strip()
    if not token:
        return None
    try:
        claims = request.app.state.auth.verifier.verify_id(token, claims["sub"])
    except (AuthError, RuntimeError):
        return None
    email = claims.get("email")
    if not email or claims.get("email_verified") not in (True, "true"):
        return None
    return email.strip().lower()


def get_current_user(claims=Depends(get_claims), db=Depends(get_db)):
    user = db.scalar(select(User).where(User.cognito_sub == claims["sub"]))
    if user is None:
        raise ApiError(HTTPStatus.FORBIDDEN, "Your account isn't set up yet. Enter the code from your care team.",
                       "not_registered")
    return user


def require_patient(user=Depends(get_current_user)):
    if user.role != "patient":
        raise ApiError(HTTPStatus.FORBIDDEN, "Only patients can do this.", "wrong_role")
    return user


def require_clinician(user=Depends(get_current_user), db=Depends(get_db)):
    """A clinician with an active clinic membership. Someone removed from their clinic keeps their sign-in
    but reaches nothing (no_clinic) until a clinic invites them again."""
    if user.role != "clinician":
        raise ApiError(HTTPStatus.FORBIDDEN, "Only clinicians can do this.", "wrong_role")
    active = db.scalar(select(ClinicMember.id).where(ClinicMember.user_id == user.id,
                                                     ClinicMember.removed_at.is_(None)))
    if active is None:
        raise ApiError(HTTPStatus.FORBIDDEN, "You're no longer part of a clinic.", "no_clinic")
    return user
