"""MoveMint API.

Local:   uvicorn backend.app.main:app --reload --port 8000   (from the repo root)
Lambda:  handler = backend.app.main.handler                  (Mangum adapter)

Endpoints:
  GET  /api/health                         liveness (no sign-in)
  GET  /api/me                             the signed-in user
  POST /api/patients                       patient sign-up with a referral code
  POST /api/referral-codes                 clinician: new code
  GET  /api/referral-codes                 clinician: their codes
  POST /api/referral-codes/{code}/expire   clinician: stop a code from working (and cancel an invite)
  POST /api/me/referral-code               patient with an account: join the code's clinician
  /api/invites                             email a code to a patient: see invites.py
  POST /api/sessions                       patient: upload a session; returns the processing summary
                                           (403 needs_baseline until that exercise has a baseline). May be
                                           sent gzipped (Content-Encoding: gzip), like baseline-sessions
  POST /api/patients/{id}/baseline-sessions
                                           clinician: upload a session recorded in clinic as a candidate
                                           baseline; the summary plus baselineCheck {usableReps, needed, ok}
  GET  /api/sessions                       saved summaries, newest first (patients: their own)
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

Errors are {"error": <plain-language message>, "code": <for the frontend>}. The session endpoints
keep data_pipeline/demo/server.py's response shapes.
"""

from datetime import datetime
from contextlib import asynccontextmanager
import hmac
from http import HTTPStatus
import json
import logging
import threading
import uuid
import zlib

from fastapi import Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response, StreamingResponse
from mangum import Mangum
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from data_pipeline.shared.config import FrontendConfig

from . import models
from .accounts import router as accounts_router
from .invites import router as invites_router
from .baseline_api import router as baseline_router
from .audit import record, router as audit_router
from .lifecycle import router as lifecycle_router
from .reminders import router as reminders_router
from .bulk_reminders import router as bulk_reminders_router
from .baselines import CAMERA_EXERCISES, baseline_check, require_baseline, pipeline_baseline_sessions
from .clinician_api import own_patient, router as clinician_router
from .patient_api import router as patient_router
from .trends import router as trends_router
from .birth_year import router as birth_year_router
from .auth import Auth
from .config import Settings
from .db import make_sessionmaker
from .deps import ApiError, get_current_user, get_db, require_clinician, require_patient
from .notify import make_sender
from .speech import make_voice, router as speech_router
from .patient_api import require_active
from .sessions import MAX_BODY_BYTES, SessionProcessor
from .reference_capture import reference_check, select_reference_sessions

LOGGER = logging.getLogger("movemint.api")


def _dumps(content):
    return json.dumps(content, indent=2, default=str)


class DemoJSONResponse(Response):
    """Serializes like the demo server (indent=2, default=str), so dates and paths look the same."""

    media_type = "application/json"

    def render(self, content):
        return _dumps(content).encode("utf-8")


def recording_part(payload):
    """Which set and side a recording is (optional, from apps that record one set at a time):
    set_index 1-5, side "left" / "right" / null. Anything else is refused before processing."""
    if payload is None:
        return
    set_index, side = payload.get("set_index"), payload.get("side")
    if set_index is not None and (type(set_index) is not int or not 1 <= set_index <= models.MAX_SETS):
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, f"set_index must be 1 to {models.MAX_SETS}.", "invalid_request")
    if side is not None and side not in models.SIDES:
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "side must be left, right or null.", "invalid_request")


def save_session(db, summary, payload, purpose="home", recorded_by=None):
    """Index one processed upload. The stored summary is exactly what POST returned.

    A home session that arrives after its result was saved (the browser stopped waiting, or retried
    later) is linked to that result here, by the recording id the result carries.
    """
    db.add(models.Session(
        purpose=purpose,
        recorded_by=recorded_by,
        session_id=payload["session_id"],
        participant_id=payload["participant_id"],
        exercise_id=payload["exercise_id"],
        set_index=payload.get("set_index"),
        side=payload.get("side"),
        captured_at=datetime.fromisoformat(payload["captured_at"]),
        landed_path=str(summary["paths"]["landed"]),
        summary=json.loads(_dumps(summary)),
    ))
    if purpose == "home":
        db.flush()
        patient_id = (select(models.User.id).where(models.User.participant_id == payload["participant_id"])
                      .scalar_subquery())
        db.execute(update(models.ExerciseResult)
                   .where(models.ExerciseResult.patient_id == patient_id,
                          models.ExerciseResult.recording_id == payload["session_id"],
                          models.ExerciseResult.session_id.is_(None))
                   .values(session_id=payload["session_id"]))
    db.commit()


def with_participant(body, participant_id):
    """The server decides whose session this is, never the browser. Bodies that aren't a JSON object
    pass through unchanged, so the pipeline rejects them with its usual message."""
    try:
        payload = json.loads(body)
    except ValueError:
        return body
    if not isinstance(payload, dict):
        return body
    payload["participant_id"] = participant_id
    return json.dumps(payload).encode("utf-8")


def read_payload(body):
    """The upload as a dict, or None if it isn't a JSON object (the pipeline then rejects it)."""
    try:
        payload = json.loads(body)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def gunzip(data):
    """A gzipped upload's bytes, refusing anything that unpacks to more than MAX_BODY_BYTES."""
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        body = inflater.decompress(data, MAX_BODY_BYTES + 1)
    except zlib.error:
        raise ApiError(HTTPStatus.BAD_REQUEST, "The upload wasn't valid gzip.", "bad_gzip") from None
    if inflater.unconsumed_tail or len(body) > MAX_BODY_BYTES:
        raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, f"body must be 1..{MAX_BODY_BYTES} bytes", "too_large")
    if not inflater.eof:
        raise ApiError(HTTPStatus.BAD_REQUEST, "The upload wasn't valid gzip.", "bad_gzip")
    return body


async def read_upload(request):
    """The upload's bytes; gzip-compressed when sent with Content-Encoding: gzip (recordings are about
    5 MB a minute as JSON, and Lambda takes at most 6 MB per request)."""
    body = await request.body()
    if request.headers.get("content-encoding", "").strip().lower() == "gzip":
        body = gunzip(body)
    return body


def body_size_error(request):
    try:
        length = int(request.headers.get("content-length") or 0)
    except ValueError:
        length = 0
    if not 0 < length <= MAX_BODY_BYTES:
        return DemoJSONResponse({"error": f"body must be 1..{MAX_BODY_BYTES} bytes"},
                                status_code=HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
    return None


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
    app.state.sender = make_sender(settings)  # how "I feel unwell" alerts go out (notify.py)
    app.state.voice = make_voice(settings)  # the coaching voice (speech.py)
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

    app.state.get_processor = get_processor  # account deletion removes stored files through it

    @app.exception_handler(ApiError)
    async def api_error(request, exc):
        return DemoJSONResponse({"error": exc.message, "code": exc.code}, status_code=exc.status,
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

    @app.get("/api/sessions")
    def list_sessions(user=Depends(get_current_user), db=Depends(get_db)):
        """Patients: their own. Clinicians: their own patients' (like every other clinician endpoint)."""
        query = select(models.Session.summary).order_by(models.Session.id.desc())
        if user.role == "patient":
            query = query.where(models.Session.participant_id == user.participant_id)
        else:
            own = (select(models.User.participant_id).join(models.Patient, models.Patient.user_id == models.User.id)
                   .where(models.Patient.clinician_id == user.id))
            query = query.where(models.Session.participant_id.in_(own))
        sessions = list(db.scalars(query))
        if user.role != "patient":
            record(db, user, "sessions.listed", commit=True, count=len(sessions))
        return sessions

    def processing_context(db, user, payload=None):
        approved, excluded = pipeline_baseline_sessions(db, user.id, user.participant_id)
        if payload is not None:
            approved = select_reference_sessions(db, user, payload, approved)
        history = list(db.scalars(select(models.Session.session_id).where(
            models.Session.participant_id == user.participant_id,
            models.Session.session_id.not_in(excluded))))
        return {"history_sessions": history, "reference_sessions": approved or None}

    async def process_and_save(db, body, *, context=None, **saved_as):
        """(status, response) for one upload: run the pipeline, then index the session."""
        processor = get_processor()
        options = (context or {}) if isinstance(processor, SessionProcessor) else {}
        status, response, payload = await run_in_threadpool(processor.process, body, **options)
        if status == HTTPStatus.OK:
            try:
                await run_in_threadpool(save_session, db, response, payload, **saved_as)
            except IntegrityError:
                db.rollback()
                LOGGER.warning("Session %s is already in the database", payload["session_id"])
                return HTTPStatus.CONFLICT, {"error": f"session {payload['session_id']} was already uploaded",
                                             "stage": "save"}
        return status, response

    @app.post("/api/sessions")
    async def create_session(request: Request, patient=Depends(require_patient), db=Depends(get_db)):
        if (error := body_size_error(request)) is not None:
            return error
        body = with_participant(await read_upload(request), patient.participant_id)
        payload = read_payload(body)
        recording_part(payload)
        details = await run_in_threadpool(db.get, models.Patient, patient.id)
        if details is not None:
            require_active(details)
        if payload is not None and isinstance(payload.get("exercise_id"), str):
            await run_in_threadpool(require_baseline, db, patient.id, payload["exercise_id"])
        context = await run_in_threadpool(processing_context, db, patient, payload)
        status, response = await process_and_save(db, body, context=context)
        return DemoJSONResponse(response, status_code=status)

    @app.post("/api/reference-sessions")
    async def create_reference_session(request: Request, patient=Depends(require_patient), db=Depends(get_db)):
        """Record three usable own reference reps without creating a workout result or clinical approval."""
        if (error := body_size_error(request)) is not None:
            return error
        body = with_participant(await read_upload(request), patient.participant_id)
        payload = read_payload(body)
        from data_pipeline.adapters.frontend import validate_payload
        try:
            validate_payload(payload)
        except ValueError as error:
            raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, str(error), "invalid_request") from None
        if payload["exercise_id"] != "sit_to_stand":
            raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "Reference recording supports sit to stand.", "invalid_request")
        details = await run_in_threadpool(db.get, models.Patient, patient.id)
        if details is not None:
            require_active(details)
        existing = await run_in_threadpool(db.scalar, select(models.Session).where(
            models.Session.participant_id == patient.participant_id, models.Session.session_id == payload["session_id"]))
        if existing is not None:
            if not isinstance(existing.summary.get("reference_capture"), dict):
                raise ApiError(HTTPStatus.CONFLICT, "That recording was already saved as an exercise.", "recording_exists")
            return existing.summary
        processor = await run_in_threadpool(get_processor)
        status, summary, parsed = await run_in_threadpool(processor.process, body, history_sessions=[], reference_sessions=[])
        if status != HTTPStatus.OK:
            return DemoJSONResponse(summary, status_code=status)
        check = await run_in_threadpool(reference_check, summary)
        summary["baselineCheck"] = check
        summary["reference_capture"] = {"ready": check["ok"], "scope": "self_recorded"}
        try:
            await run_in_threadpool(save_session, db, summary, parsed)
        except IntegrityError:
            db.rollback()
            raise ApiError(HTTPStatus.CONFLICT, "That recording has already been saved.", "recording_exists") from None
        return summary

    @app.post("/api/coaching/prepare")
    async def prepare_coaching(request: Request, patient=Depends(require_patient), db=Depends(get_db)):
        """Warm model and approved references while the patient reads the safety check."""
        if (error := body_size_error(request)) is not None:
            return error
        payload = read_payload(await read_upload(request))
        if payload is None or payload.get("exercise_id") != "sit_to_stand" or payload.get("camera_view", "front") not in ("front", "side"):
            raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "Choose a supported exercise and camera view.", "invalid_request")
        details = await run_in_threadpool(db.get, models.Patient, patient.id)
        if details is not None:
            require_active(details)
        await run_in_threadpool(require_baseline, db, patient.id, payload["exercise_id"])
        processor = await run_in_threadpool(get_processor)
        if not isinstance(processor, SessionProcessor) or processor.analysis is None:
            return {"status": "unavailable"}
        references = None
        if processor.analysis.fast_live_enabled:
            approved, _ = await run_in_threadpool(pipeline_baseline_sessions, db, patient.id, patient.participant_id)
            approved = await run_in_threadpool(select_reference_sessions, db, patient, payload, approved)
            references = await run_in_threadpool(processor.live_inference.prepare, patient.participant_id,
                                                 payload["exercise_id"], payload.get("camera_view", "front"), approved)
        return {**processor.analysis.settings(), "reference_reps_used": references}

    @app.post("/api/coaching")
    async def live_coaching(request: Request, patient=Depends(require_patient), db=Depends(get_db)):
        """Authenticated, ephemeral pose snapshot; emit only complete, validated cues."""
        if (error := body_size_error(request)) is not None:
            return error
        body = with_participant(await read_upload(request), patient.participant_id)
        payload = read_payload(body)
        recording_part(payload)
        if payload is None or payload.get("exercise_id") != "sit_to_stand":
            raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "Coaching is available for sit to stand.", "invalid_request")
        from data_pipeline.adapters.frontend import validate_payload
        try:
            validate_payload(payload)
        except ValueError as error:
            raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, str(error), "invalid_request") from None
        details = await run_in_threadpool(db.get, models.Patient, patient.id)
        if details is not None:
            require_active(details)
        await run_in_threadpool(require_baseline, db, patient.id, payload["exercise_id"])
        processor = await run_in_threadpool(get_processor)
        if isinstance(processor, SessionProcessor) and processor.analysis is not None and processor.analysis.fast_live_enabled:
            approved, _ = await run_in_threadpool(pipeline_baseline_sessions, db, patient.id, patient.participant_id)
            approved = await run_in_threadpool(select_reference_sessions, db, patient, payload, approved)
            context = {"history_sessions": [], "reference_sessions": approved or None}
        else:
            context = await run_in_threadpool(processing_context, db, patient, payload)

        if isinstance(processor, SessionProcessor) and payload.get("live_context_token"):
            from .live_inference import ContextExpired
            try:
                if processor.analysis is None or not processor.analysis.fast_live_enabled:
                    raise ContextExpired("Fast live mode is disabled")
                processor.live_inference.validate_context(payload, context["reference_sessions"])
            except ContextExpired:
                raise ApiError(HTTPStatus.CONFLICT, "Live context expired; resend calibration", "coaching_context_expired") from None

        def events():
            try:
                options = {"validated_payload": payload} if isinstance(processor, SessionProcessor) else {}
                for event in processor.preview(body, **context, **options):
                    yield json.dumps(event, allow_nan=False, default=str) + "\n"
            except Exception:
                LOGGER.exception("Live coaching failed")
                yield json.dumps({"type": "error", "message": "Coaching is unavailable. You can keep counting."}) + "\n"

        return StreamingResponse(events(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/api/patients/{patient_id}/baseline-sessions")
    async def create_baseline_session(patient_id: uuid.UUID, request: Request,
                                      clinician=Depends(require_clinician), db=Depends(get_db)):
        """A session recorded on the clinician's computer, saved as the patient's (purpose "baseline").

        It isn't the baseline until the clinician approves it (POST /api/patients/{id}/baselines);
        baselineCheck says whether it has enough usable reps to be approved.
        """
        user, _ = await run_in_threadpool(own_patient, db, clinician, patient_id)
        if (error := body_size_error(request)) is not None:
            return error
        body = with_participant(await read_upload(request), user.participant_id)
        payload = read_payload(body)
        recording_part(payload)
        exercise_id = payload.get("exercise_id") if payload else None
        if isinstance(exercise_id, str) and exercise_id not in CAMERA_EXERCISES:
            raise ApiError(HTTPStatus.BAD_REQUEST, "The camera can't record this exercise yet.", "no_camera_counter")
        status, response = await process_and_save(db, body, purpose="baseline", recorded_by=clinician.id)
        if status == HTTPStatus.OK:
            await run_in_threadpool(record, db, clinician, "baseline.recorded", user.id, True,
                                    sessionId=response["session_id"], exerciseId=exercise_id)
            response = {**response, "baselineCheck": baseline_check(response)}
        return DemoJSONResponse(response, status_code=status)

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()
handler = Mangum(app, lifespan="off")
