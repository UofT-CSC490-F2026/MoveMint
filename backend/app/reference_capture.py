"""Patient-recorded movement references, separate from clinician baseline approval."""

from http import HTTPStatus

from sqlalchemy import select

from . import models
from .deps import ApiError


def reference_check(summary):
    """Use the demo's reference eligibility rules on unrounded feature rows."""
    from form_analysis.references import REFERENCE_REPS, reference_eligible
    from form_analysis.session_data import load_session_features

    rows = load_session_features(summary["paths"])
    usable = sum(reference_eligible(row) for row in rows if row["recording_id"] == summary["recording_id"])
    return {"usableReps": usable, "needed": REFERENCE_REPS, "ok": usable >= REFERENCE_REPS}


def select_reference_sessions(db, user, payload, approved):
    """Prefer an explicitly selected own recording; otherwise reuse approved or recent own refs."""
    exercise = payload.get("exercise_id")
    view = payload.get("camera_view", "front")
    requested = payload.get("reference_session_id")
    if requested is not None and (not isinstance(requested, str) or not 1 <= len(requested) <= 64):
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "Invalid reference recording.", "invalid_reference")
    if approved and requested is None:
        return approved
    query = select(models.Session).where(models.Session.participant_id == user.participant_id,
                                         models.Session.exercise_id == exercise, models.Session.purpose == "home")
    if requested is not None:
        query = query.where(models.Session.session_id == requested)
    for session in db.scalars(query.order_by(models.Session.id.desc())):
        marker = session.summary.get("reference_capture", {})
        if isinstance(marker, dict) and marker.get("ready") is True and session.summary.get("camera_view") == view:
            return [session.session_id]
    if requested is not None:
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY,
                       "That reference recording isn't available for this exercise and camera view.", "invalid_reference")
    return approved or []
