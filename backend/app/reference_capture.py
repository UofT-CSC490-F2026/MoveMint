"""The reference check a clinic baseline recording must pass before approval."""


def reference_check(summary):
    """Count reps the classifier can use as references, from the unrounded feature rows."""
    from form_analysis.references import REFERENCE_REPS, reference_eligible
    from form_analysis.session_data import load_session_features

    rows = load_session_features(summary["paths"])
    usable = sum(reference_eligible(row) for row in rows if row["recording_id"] == summary["recording_id"])
    return {"usableReps": usable, "needed": REFERENCE_REPS, "ok": usable >= REFERENCE_REPS}
