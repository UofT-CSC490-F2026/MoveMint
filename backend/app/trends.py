"""Each exercise over time, week by week, for a clinician (patient detail's per-exercise charts).

  GET /api/patients/{id}/exercise-trends?weeks=12

Weeks are the patient's calendar weeks (Monday first) in their own time zone, oldest first, and this
week (so far) last. Every week is listed, including weeks with nothing saved (sessions 0, values null),
so gaps show as gaps: nothing is filled in.

Per exercise, per week:
  sessions   results saved
  sets       sets done (a result saved before set-by-set counts as one set)
  total      reps, or seconds held, over every set and side
  perSet     total / sets, one decimal
  bestSet    the most in one set on one side
  sides      {"left": total, "right": total} for exercises done on each side, else null
  loadKg     the heaviest load prescribed that week, when the clinician gave kg; else null
The unit (reps or seconds) comes from the exercise registry (exercises/<id>.json).
"""

from collections import defaultdict
from datetime import timedelta
import uuid
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from .core import clock
from .core.clock import as_utc, day_bounds
from . import patient_api
from .audit import record
from .deps import get_db, require_clinician
from .exercises import EXERCISES, target_key
from .models import ExerciseResult
from .patient_api import active_items

router = APIRouter(prefix="/api")


def result_sets(result):
    """[[{side, reps, seconds}, ...], ...]: one list per set. Older results are one set (their sides)."""
    if result.sets:
        return [entry.get("sides") or [] for entry in result.sets]
    return [result.sides or []]


def empty_week(week_start):
    return {"weekStart": week_start.isoformat(), "sessions": 0, "sets": 0, "total": 0, "perSet": None, "bestSet": None,
            "sides": None, "loadKg": None}


def exercise_trends(db, user, patient, weeks, now):
    tz = ZoneInfo(patient.timezone)
    today = now.astimezone(tz).date()
    first = today - timedelta(days=today.weekday()) - timedelta(weeks=weeks - 1)
    start, _ = day_bounds(first, tz)
    if (since := patient_api.shared_since(patient)) is not None:  # "Start fresh": only from when they joined
        start = max(start, since)
    _, end = day_bounds(today, tz)
    results = list(db.scalars(select(ExerciseResult).where(
        ExerciseResult.patient_id == user.id, ExerciseResult.created_at >= start, ExerciseResult.created_at < end)
        .order_by(ExerciseResult.created_at, ExerciseResult.id)))

    # Current plan first, in plan order; then anything else done in these weeks.
    ordered = list(dict.fromkeys(item.exercise_id for item in active_items(db, user.id, today)))
    ordered += sorted({r.exercise_id for r in results} - set(ordered))

    by_week = defaultdict(list)  # (exercise, week start) -> results
    for result in results:
        day = as_utc(result.created_at).astimezone(tz).date()
        by_week[(result.exercise_id, day - timedelta(days=day.weekday()))].append(result)

    exercises = []
    for exercise_id in ordered:
        registered = EXERCISES.get(exercise_id)
        unit = target_key(exercise_id) if registered else "reps"
        value_key = "seconds" if unit == "seconds" else "reps"
        per_side = bool(registered and registered["sides"] == "each")
        rows = []
        for index in range(weeks):
            week_start = first + timedelta(weeks=index)
            week = by_week.get((exercise_id, week_start), [])
            row = empty_week(week_start)
            if week:
                sets = [s for result in week for s in result_sets(result)]
                values = [side.get(value_key) or 0 for s in sets for side in s]
                total = sum(values)
                sides = defaultdict(float)
                for s in sets:
                    for side in s:
                        if side.get("side"):
                            sides[side["side"]] += side.get(value_key) or 0
                kgs = [r.target["load"]["kg"] for r in week
                       if isinstance(r.target, dict) and isinstance(r.target.get("load"), dict) and r.target["load"].get("kg")]
                row.update(sessions=len(week), sets=len(sets), total=_number(total),
                           perSet=round(total / len(sets), 1) if sets else None,
                           bestSet=_number(max(values)) if values else None,
                           sides={side: _number(value) for side, value in sorted(sides.items())} if per_side and sides else None,
                           loadKg=max(kgs) if kgs else None)
            rows.append(row)
        exercises.append({"exerciseId": exercise_id, "unit": unit, "perSide": per_side, "weeks": rows})
    return {"from": first.isoformat(), "to": today.isoformat(), "timezone": patient.timezone, "weeks": weeks,
            "exercises": exercises}


def _number(value):
    """Whole numbers as ints (10, not 10.0); seconds held keep one decimal."""
    return int(value) if float(value).is_integer() else round(value, 1)


@router.get("/patients/{patient_id}/exercise-trends")
def get_exercise_trends(patient_id: uuid.UUID, weeks: int = Query(12, ge=1, le=52),
                        clinician=Depends(require_clinician), db=Depends(get_db)):
    from .access import patient_for  # here to avoid an import cycle

    user, patient = patient_for(db, clinician, patient_id, "view")
    record(db, clinician, "trends.viewed", user.id, commit=True, weeks=weeks)
    return exercise_trends(db, user, patient, weeks, clock.utcnow())
