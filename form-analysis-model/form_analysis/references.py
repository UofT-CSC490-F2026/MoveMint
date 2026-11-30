"""Chronological, participant/view-scoped references for live assessments.

Offline training uses its own choice in data.prepare_references: each person's first three correct reps.
"""

from datetime import datetime
import math

from data_pipeline.shared.features import N_CALIBRATION_REPS
from data_pipeline.shared.segmentation import SEATED_MAX_DEG

REFERENCE_REPS = N_CALIBRATION_REPS


def reference_eligible(row: dict) -> bool:
    """Camera calibration and movement quality must both support a reference."""
    from .exercise_model import RECIPES
    recipe = RECIPES.get(row.get("exercise_id"))
    if recipe:
        return (row.get("is_usable") is True and row.get("calibration_status") == "ok"
                and row.get("rep_duration_ms", 0) > 0
                and all(row.get(name) is not None and math.isfinite(row[name]) for _, name, _ in recipe["inputs"])
                and row.get("arm_peak_elevation_deg" if row["exercise_id"] == "shoulder_abduction" else "leg_peak_abduction_deg", 0) >= 12)
    return (row.get("is_usable") is True and row.get("calibration_status") == "ok"
            and all(row.get(name) is not None and math.isfinite(row[name])
                    for name in ("knee_rom_deg", "rep_duration_ms", "trunk_lean_max_deg", "knee_peak_velocity_norm"))
            and row["knee_rom_deg"] >= 1 and row["rep_duration_ms"] > 0
            # Shallow attempts are assessable, but must not become references.
            and (row.get("knee_angle_min_deg") is None or row["knee_angle_min_deg"] < SEATED_MAX_DEG))


def reference_order(row: dict, sources: dict) -> tuple[float, int, str, int]:
    return (datetime.fromisoformat(sources[row["recording_id"]]["captured_at"]).timestamp(),
            row["start_ms"], row["recording_id"], row["rep_index"])


def select_references(
    rows: list[dict], sources: dict, participant: str, view: str | None, exercise_id: str | None = None
) -> list[dict]:
    """Reserve the earliest eligible reps in the same participant/camera scope."""
    candidates = [row for row in rows if row["participant_id"] == participant
                  and row.get("camera_view") == view and reference_eligible(row)
                  and (exercise_id is None or row.get("exercise_id") == exercise_id)]
    return sorted(candidates, key=lambda row: reference_order(row, sources))[:REFERENCE_REPS]
