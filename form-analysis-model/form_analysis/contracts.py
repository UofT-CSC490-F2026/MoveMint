"""Shared feature identifiers and JSON record conventions.

Records remain dictionaries to match the existing Parquet and HTTP contracts.
These helpers centralize conventions without wrapping every measurement in a
new object or coupling domain logic to a storage format.
"""

import json
from collections.abc import Mapping
from typing import Any, TypeAlias

FEATURES = (
    "knee_rom_ratio_to_baseline",
    "rep_duration_ratio_to_baseline",
    "knee_peak_velocity_norm",
    "knee_rom_pct_of_person_max",
    "trunk_lean_delta_deg",
    "knee_asymmetry_delta_deg",
)
REQUIRED_FEATURES = FEATURES[:5]
RAW_COLUMNS = (
    "knee_rom_deg",
    "rep_duration_ms",
    "hip_rom_deg",
    "trunk_lean_max_deg",
    "knee_asymmetry_max_deg",
    "knee_peak_velocity_norm",
)
KEYS = ["recording_id", "rep_index"]
LEGACY_INPUT_VERSION = "six_features_v1"
FORM_FEATURES = tuple(name for name in FEATURES if name != "rep_duration_ratio_to_baseline")
FORM_INPUT_VERSION = "form_without_duration_v1"
RepKey: TypeAlias = tuple[str, int]


def rep_key(row: Mapping[str, Any]) -> RepKey:
    return row["recording_id"], row["rep_index"]


def movement_events(row: Mapping[str, Any]) -> list[dict]:
    return json.loads(row.get("movement_events_json") or "[]")


def exercise_metadata(row: Mapping[str, Any]) -> dict:
    exercise_id = row["exercise_id"]
    return row.get("exercise", {
        "id": exercise_id,
        "name": row.get("exercise_name", exercise_id.replace("_", " ").capitalize()),
    })
