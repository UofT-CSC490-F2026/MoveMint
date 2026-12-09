"""Session uploads and live coaching: the endpoints that run the pose pipeline.

  POST /api/sessions                           patient: upload a session; returns the processing summary
                                               (403 needs_baseline until that exercise has a baseline)
  GET  /api/sessions                           saved summaries, newest first (patients: their own)
  POST /api/coaching/prepare                   patient: warm the model and references before live coaching
  POST /api/coaching                           patient: one pose snapshot in, coaching cues out (NDJSON stream)
  POST /api/patients/{id}/baseline-sessions    clinician: a session recorded in clinic as a candidate baseline;
                                               the summary plus baselineCheck {usableReps, needed, ok}

Uploads may be gzipped (Content-Encoding: gzip). The processor (sessions.SessionProcessor) is built once per
app by create_app's get_processor and reached through request.app.state, so live-coaching context stays in one
place (one uvicorn worker). The responses keep data_pipeline/demo/server.py's shapes.
"""

from datetime import datetime
from http import HTTPStatus
import json
import logging
import uuid
import zlib

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from . import models, patient_api
from .access import patient_for, visible_patients
from .audit import record
from .baselines import (CAMERA_EXERCISES, baseline_check, coaching_references, pipeline_baseline_sessions,
                        require_baseline, store_baseline_check)
from .core.clock import as_utc
from .core.responses import DemoJSONResponse, dumps
from .deps import ApiError, get_current_user, get_db, require_clinician, require_patient
from .patient_api import require_active
from .sessions import MAX_BODY_BYTES, SessionProcessor
from .baselines import demo_self_baseline

LOGGER = logging.getLogger("movemint.api")

router = APIRouter(prefix="/api")


# ------------------------------------------------------------------------------------------- uploads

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
        summary=json.loads(dumps(summary)),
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


# ------------------------------------------------------------------------------------------- helpers

def shared_sessions(db, summaries):
    """Leave out sessions from before a "Start fresh" join (patient_api.shared_since): recorded before
    they joined, or with no recording time."""
    participants = {summary.get("participant_id") for summary in summaries}
    since = {participant: patient_api.shared_since(patient) for participant, patient in db.execute(
        select(models.User.participant_id, models.Patient).join(models.Patient, models.Patient.user_id == models.User.id)
        .where(models.User.participant_id.in_(participants), models.Patient.history_shared_since.is_not(None)))}
    if not since:
        return summaries
    times = dict(db.execute(select(models.Session.session_id, models.Session.captured_at)
                            .where(models.Session.participant_id.in_(since))).all())

    def shared(summary):
        start = since.get(summary.get("participant_id"))
        captured = times.get(summary.get("session_id"))
        return start is None or (captured is not None and as_utc(captured) >= start)
    return [summary for summary in summaries if shared(summary)]


def processing_context(db, user):
    _, excluded = pipeline_baseline_sessions(db, user.id, user.participant_id)
    history = list(db.scalars(select(models.Session.session_id).where(
        models.Session.participant_id == user.participant_id,
        models.Session.session_id.not_in(excluded))))
    return {"history_sessions": history, "reference_sessions": coaching_references(db, user)}


async def process_and_save(request, db, body, *, context=None, **saved_as):
    """(status, response) for one upload: run the pipeline, then index the session."""
    processor = request.app.state.get_processor()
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


# ----------------------------------------------------------------------------------------- endpoints

@router.get("/sessions")
def list_sessions(user=Depends(get_current_user), db=Depends(get_db)):
    """Patients: their own. Clinicians: those of the patients they can view (access.py)."""
    query = select(models.Session.summary).order_by(models.Session.id.desc())
    if user.role == "patient":
        query = query.where(models.Session.participant_id == user.participant_id)
    else:
        visible = select(models.User.participant_id).where(models.User.id.in_(visible_patients(db, user)))
        query = query.where(models.Session.participant_id.in_(visible))
    sessions = list(db.scalars(query))
    if user.role != "patient":
        sessions = shared_sessions(db, sessions)
        record(db, user, "sessions.listed", commit=True, count=len(sessions))
    return sessions


@router.post("/sessions")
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
        if not demo_self_baseline(request, payload["exercise_id"]):
            await run_in_threadpool(require_baseline, db, patient.id, payload["exercise_id"])
    context = await run_in_threadpool(processing_context, db, patient)
    if payload and demo_self_baseline(request, payload.get("exercise_id")):
        context = {"history_sessions": [], "reference_sessions": [payload["session_id"]]}
    status, response = await process_and_save(request, db, body, context=context)
    return DemoJSONResponse(response, status_code=status)


@router.post("/coaching/prepare")
async def prepare_coaching(request: Request, patient=Depends(require_patient), db=Depends(get_db)):
    """Warm model and approved references while the patient reads the safety check."""
    if (error := body_size_error(request)) is not None:
        return error
    payload = read_payload(await read_upload(request))
    if payload is None or payload.get("exercise_id") not in CAMERA_EXERCISES or payload.get("camera_view", "front") not in ("front", "side", "oblique"):
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "Choose a supported exercise and camera view.", "invalid_request")
    details = await run_in_threadpool(db.get, models.Patient, patient.id)
    if details is not None:
        require_active(details)
    if not demo_self_baseline(request, payload["exercise_id"]):
        await run_in_threadpool(require_baseline, db, patient.id, payload["exercise_id"])
    processor = await run_in_threadpool(request.app.state.get_processor)
    if not isinstance(processor, SessionProcessor) or processor.analysis is None:
        return {"status": "unavailable"}
    references = None
    if processor.analysis.fast_live_enabled:
        sessions = await run_in_threadpool(coaching_references, db, patient)
        references = await run_in_threadpool(processor.live_inference.prepare, patient.participant_id,
                                             payload["exercise_id"], payload.get("camera_view", "front"), sessions)
    return {**processor.analysis.settings(payload["exercise_id"]), "reference_reps_used": references}


@router.post("/coaching")
async def live_coaching(request: Request, patient=Depends(require_patient), db=Depends(get_db)):
    """Authenticated, ephemeral pose snapshot; emit only complete, validated cues."""
    if (error := body_size_error(request)) is not None:
        return error
    body = with_participant(await read_upload(request), patient.participant_id)
    payload = read_payload(body)
    recording_part(payload)
    if payload is None or payload.get("exercise_id") not in CAMERA_EXERCISES:
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "Choose an exercise that supports camera coaching.", "invalid_request")
    from data_pipeline.adapters.frontend import validate_payload
    try:
        validate_payload(payload)
    except ValueError as error:
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, str(error), "invalid_request") from None
    details = await run_in_threadpool(db.get, models.Patient, patient.id)
    if details is not None:
        require_active(details)
    if not demo_self_baseline(request, payload["exercise_id"]):
        await run_in_threadpool(require_baseline, db, patient.id, payload["exercise_id"])
    processor = await run_in_threadpool(request.app.state.get_processor)
    if isinstance(processor, SessionProcessor) and processor.analysis is not None and processor.analysis.fast_live_enabled:
        references = await run_in_threadpool(coaching_references, db, patient)
        context = {"history_sessions": [], "reference_sessions": references}
    else:
        context = await run_in_threadpool(processing_context, db, patient)

    if demo_self_baseline(request, payload["exercise_id"]):
        context = {"history_sessions": [], "reference_sessions": [payload["session_id"]]}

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


@router.post("/patients/{patient_id}/baseline-sessions")
async def create_baseline_session(patient_id: uuid.UUID, request: Request,
                                  clinician=Depends(require_clinician), db=Depends(get_db)):
    """A session recorded on the clinician's computer, saved as the patient's (purpose "baseline").

    It isn't the baseline until the clinician approves it (POST /api/patients/{id}/baselines);
    baselineCheck says whether it has enough usable reps to be approved.
    """
    user, _ = await run_in_threadpool(patient_for, db, clinician, patient_id, "edit")
    if (error := body_size_error(request)) is not None:
        return error
    body = with_participant(await read_upload(request), user.participant_id)
    payload = read_payload(body)
    recording_part(payload)
    exercise_id = payload.get("exercise_id") if payload else None
    if isinstance(exercise_id, str) and exercise_id not in CAMERA_EXERCISES:
        raise ApiError(HTTPStatus.BAD_REQUEST, "The camera can't record this exercise yet.", "no_camera_counter")
    # A candidate is checked on its own: it must not rebuild or borrow from
    # historical recordings, including rejected and unrelated exercises.
    status, response = await process_and_save(request, db, body, purpose="baseline", recorded_by=clinician.id,
                                              context={"history_sessions": [], "reference_sessions": []})
    if status == HTTPStatus.OK:
        await run_in_threadpool(record, db, clinician, "baseline.recorded", user.id, True,
                                sessionId=response["session_id"], exerciseId=exercise_id)
        check = await run_in_threadpool(baseline_check, response)
        await run_in_threadpool(store_baseline_check, db, response["session_id"], check)
        response = {**response, "baselineCheck": check}
    return DemoJSONResponse(response, status_code=status)
