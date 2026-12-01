"""MoveMint API.

Local:   uvicorn backend.app.main:app --reload --port 8000   (from the repo root)
Prod:    the API image runs this app with one uvicorn worker (infra/containers/api/Dockerfile)
Lambda:  handler = backend.app.main.handler                  (Mangum adapter; not deployed)

Endpoints:
  GET  /api/health                         liveness (no sign-in)
  GET  /api/me                             the signed-in user
  POST /api/patients                       patient sign-up with a referral code
  POST /api/referral-codes                 clinician: new code
  GET  /api/referral-codes                 clinician: their codes
  POST /api/referral-codes/{code}/expire   clinician: stop a code from working (and cancel an invite)
  POST /api/me/referral-code               patient with an account: join the code's clinician
  /api/invites                             email a code to a patient: see invites.py
  POST /api/sessions, GET /api/sessions, POST /api/coaching, POST /api/coaching/prepare,
  POST /api/patients/{id}/baseline-sessions
                                           session uploads and live coaching: see sessions_api.py
  GET  /api/today, POST /api/results, POST /api/alerts/unwell, /api/me/emergency-contact,
  GET  /api/me/progress                    patient endpoints: see patient_api.py
  GET  /api/patients, GET /api/patients/{id}, PUT /api/patients/{id}/plan
                                           clinician endpoints: see clinician_api.py
  GET/POST /api/patients/{id}/baselines    clinician: see baseline_api.py
  /api/patients/{id}/audit, /api/me/audit  the audit log: see audit.py
  /api/me/reminder                         daily reminder settings: see reminders.py
  pause / resume / discharge / transfer, /api/clinicians, /api/me/export, DELETE /api/me: see lifecycle.py
  /api/me/display                          text size, colours, camera layout: see accounts.py
  POST /api/speech                         the coaching voice: text -> MP3 (Polly): see speech.py

This module only builds the app: settings, shared services on app.state, the origin check, error handlers
and the routers. Errors are {"error": <plain-language message>, "code": <for the frontend>}.
"""

from contextlib import asynccontextmanager
import hmac
from http import HTTPStatus
import logging
import threading

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from mangum import Mangum
from starlette.exceptions import HTTPException as StarletteHTTPException

from data_pipeline.shared.config import FrontendConfig

from .accounts import router as accounts_router
from .audit import router as audit_router
from .auth import Auth
from .baseline_api import router as baseline_router
from .birth_year import router as birth_year_router
from .bulk_reminders import router as bulk_reminders_router
from .clinic_api import router as clinic_router
from .clinician_api import router as clinician_router
from .clinician_invites import router as clinician_invites_router
from .config import Settings
from .core.responses import DemoJSONResponse
from .db import make_sessionmaker
from .deps import ApiError
from .invites import router as invites_router
from .lifecycle import router as lifecycle_router
from .notify import make_sender
from .patient_api import router as patient_router
from .ratelimit import SIGNUPS_PER_HOUR, SlidingWindow
from .reminders import router as reminders_router
from .sessions import SessionProcessor
from .sessions_api import router as sessions_router
from .speech import make_voice, router as speech_router
from .trends import router as trends_router


def create_app(settings=None, processor=None, engine=None):
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            if isinstance(app.state.processor, SessionProcessor):
                await run_in_threadpool(app.state.processor.close)

    app = FastAPI(title="MoveMint API", default_response_class=DemoJSONResponse, lifespan=lifespan)
    app.state.settings = settings
    app.state.auth = Auth(settings)
    app.state.processor = processor
    # How "I feel unwell" alerts, invites and bulk reminders go out (notify.py): quick, since someone waits.
    app.state.sender = make_sender(settings, quick=True)
    app.state.voice = make_voice(settings)  # the coaching voice (speech.py)
    app.state.signup_limit = SlidingWindow(SIGNUPS_PER_HOUR, 3600)  # free sign-ups per address (ratelimit.py)
    # Built on first use (see deps.get_db), so a Lambda cold start opens no connection.
    app.state.sessionmaker = make_sessionmaker(engine) if engine is not None else None
    processor_lock = threading.Lock()

    if settings.origin_secret:
        expected = settings.origin_secret.encode()

        @app.middleware("http")
        async def only_through_cloudfront(request, call_next):
            sent = request.headers.get("x-origin-secret", "").encode()
            if not hmac.compare_digest(sent, expected):
                return DemoJSONResponse({"error": "Forbidden", "code": "forbidden_origin"},
                                        status_code=HTTPStatus.FORBIDDEN)
            return await call_next(request)

    def get_processor():
        with processor_lock:
            if app.state.processor is None:
                app.state.processor = SessionProcessor(FrontendConfig.load(settings.frontend_config),
                                                       model_path=settings.form_model_path)
        return app.state.processor

    # The one processor: session uploads and live coaching (sessions_api.py) and account deletion use it.
    app.state.get_processor = get_processor

    @app.exception_handler(ApiError)
    async def api_error(request, exc):
        return DemoJSONResponse({"error": exc.message, "code": exc.code, **exc.extra}, status_code=exc.status,
                                headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return DemoJSONResponse({"error": "Some details are missing or not valid.", "code": "invalid_request",
                                 "details": exc.errors()}, status_code=HTTPStatus.UNPROCESSABLE_ENTITY)

    @app.exception_handler(StarletteHTTPException)
    async def unknown_path(request, exc):
        if exc.status_code in (HTTPStatus.NOT_FOUND, HTTPStatus.METHOD_NOT_ALLOWED):
            return DemoJSONResponse({"error": f"unknown path {request.url.path}"}, status_code=HTTPStatus.NOT_FOUND)
        return DemoJSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    app.include_router(accounts_router)
    app.include_router(invites_router)
    app.include_router(clinician_invites_router)
    app.include_router(clinic_router)
    app.include_router(patient_router)
    app.include_router(trends_router)
    app.include_router(birth_year_router)
    app.include_router(clinician_router)
    app.include_router(baseline_router)
    app.include_router(audit_router)
    app.include_router(reminders_router)
    app.include_router(bulk_reminders_router)
    app.include_router(lifecycle_router)
    app.include_router(speech_router)
    app.include_router(sessions_router)  # uploads and live coaching (sessions_api.py)

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
handler = Mangum(app, lifespan="off")
