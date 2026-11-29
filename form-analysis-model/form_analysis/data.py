"""Validate gold inputs and create disjoint calibration references from correct reps."""

from collections.abc import Iterable
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from data_pipeline.shared.features import N_CALIBRATION_REPS, apply_baselines, build_baselines
from data_pipeline.shared.gold_schema import FEATURE_SET_VERSION, SPLIT_VERSION
from data_pipeline.shared.movement_features import FEATURES as MOVEMENT_FEATURES, VERSION

# Re-export established imports used by the command scripts and integrations.
from .contracts import FEATURES, KEYS, RAW_COLUMNS
from .paths import ROOT

__all__ = [
    "FEATURES", "KEYS", "RAW_COLUMNS", "ROOT", "build_baselines",
    "calibrated_rep", "load_gold", "prepare_references", "require_columns",
    "model_input", "MOVEMENT_REFERENCES", "relative_movement", "relative_movement_frame",
    "SHIFT_FEATURES", "reference_shifts",
]
# How movement measurements enter a model: as measured, or as differences from
# the same person's reference reps. Absolute values shift with sensor, camera and
# dataset protocol (for example how arms are held); personal differences do not.
MOVEMENT_REFERENCES = ("raw", "person_relative")
# Distances from the person's own reference reps, so both directions count:
# feet wider or narrower than the references, and wrists anywhere away from
# where the references held them. Null when the rep or references lack them.
SHIFT_FEATURES = ("stance_width_shift", "arm_position_shift")
# Normal rep-to-rep variation is ignored: only the part of a shift beyond this counts.
# KINECAL's normal reps: stance shifts reach about 0.25 hip widths (95th percentile);
# Kinect wrist tracking makes arm shifts noisier.
SHIFT_TOLERANCE = {"stance_width_shift": 0.3, "arm_position_shift": 0.35}
WRIST_AXES = ("forward", "up", "out")


def _shifts(values: pd.DataFrame, medians: pd.DataFrame) -> pd.DataFrame:
    """Row-wise shifts from measured values and matching reference medians."""
    def get(frame, name):
        return frame[name].to_numpy(dtype=float) if name in frame else np.full(len(frame), np.nan)

    out = pd.DataFrame(index=values.index)
    out["stance_width_shift"] = np.abs(get(values, "stance_width_norm") - get(medians, "stance_width_norm"))
    sides = []
    for side in ("left", "right"):
        names = [f"{side}_wrist_{axis}_norm" for axis in WRIST_AXES]
        difference = np.column_stack([get(values, n) - get(medians, n) for n in names])
        sides.append(np.linalg.norm(difference, axis=1))  # NaN unless all three are known
    with np.errstate(all="ignore"):
        stacked = np.column_stack(sides)
        known = np.isfinite(stacked).any(axis=1)
        out["arm_position_shift"] = np.where(known, np.nanmax(np.where(np.isfinite(stacked), stacked, -np.inf), axis=1), np.nan)
    for name, tolerance in SHIFT_TOLERANCE.items():
        out[name] = np.maximum(out[name] - tolerance, 0.0)  # NaN stays NaN
    return out


def reference_shifts(row: dict, calibration: list[dict]) -> dict:
    """SHIFT_FEATURES for one rep, using the medians of its reference reps."""
    names = ["stance_width_norm", *(f"{side}_wrist_{axis}_norm" for side in ("left", "right") for axis in WRIST_AXES)]

    def value(r, name):
        v = r.get(name)
        return float(v) if v is not None and np.isfinite(float(v)) else np.nan

    medians = {}
    for name in names:
        observed = [value(r, name) for r in calibration]
        observed = [v for v in observed if np.isfinite(v)]
        medians[name] = float(np.median(observed)) if observed else np.nan
    shifts = _shifts(pd.DataFrame([{n: value(row, n) for n in names}]), pd.DataFrame([medians]))
    return {name: (float(shifts[name].iloc[0]) if np.isfinite(shifts[name].iloc[0]) else None)
            for name in SHIFT_FEATURES}


def require_columns(frame: pd.DataFrame, columns: Iterable[str], context: str) -> None:
    missing = set(columns) - set(frame.columns)
    if missing:
        raise ValueError(f"{context}: missing columns {sorted(missing)}")


def model_input(row) -> dict:
    """Prediction measurements with JSON-style nulls; labels never enter inference."""
    columns = [
        *KEYS, *RAW_COLUMNS, "participant_id", "exercise_id", "is_usable", "signal_leg",
        "knee_angle_min_deg", "knee_angle_max_deg", *MOVEMENT_FEATURES,
        "movement_feature_version", "movement_events_json",
    ]
    def plain(value):
        if isinstance(value, np.generic):
            value = value.item()
        return None if isinstance(value, float) and not math.isfinite(value) else value
    return {name: plain(row[name]) for name in columns if name in row}


def load_gold(path: Path) -> pd.DataFrame:
    """Join frozen participant roles; reject ambiguous identities and unsupported data."""
    rows = pq.read_table(path / "rep_features.parquet").to_pandas()
    splits = pq.read_table(path / "participant_splits.parquet").to_pandas()
    required = KEYS + list(RAW_COLUMNS) + [
        "participant_id", "source_dataset", "exercise_id", "label_correct",
        "label_source", "label_reviewed", "is_usable", "feature_set_version", *FEATURES,
    ]
    require_columns(rows, required, str(path))
    require_columns(splits, ["participant_id", "source_dataset", "split_version", "split_role"], str(path))
    if rows[KEYS].isna().any().any() or rows.duplicated(KEYS).any():
        raise ValueError(f"{path}: rep keys must be non-null and unique")
    if rows[["participant_id", "source_dataset"]].isna().any().any():
        raise ValueError(f"{path}: participant and dataset identities are required")
    if set(rows.exercise_id) != {"sit_to_stand"}:
        raise ValueError(f"{path}: only sit_to_stand is supported")
    if set(rows.feature_set_version) != {FEATURE_SET_VERSION}:
        raise ValueError(f"{path}: unsupported feature_set_version")
    if not rows.label_correct.map(lambda value: isinstance(value, (bool, np.bool_))).all():
        raise ValueError(f"{path}: label_correct must contain booleans, without nulls")
    if not rows.is_usable.map(lambda value: isinstance(value, (bool, np.bool_))).all():
        raise ValueError(f"{path}: is_usable must contain booleans, without nulls")
    if rows.label_source.eq("synthetic").any():
        raise ValueError(f"{path}: synthetic data is not supported in this real-data evaluation")
    assumed = rows.label_source.eq("assumed_normal")
    if (~rows.loc[assumed, "label_correct"]).any() or rows.loc[assumed, "label_reviewed"].eq(True).any():
        raise ValueError(f"{path}: assumed_normal must be unreviewed and cohort-assumed correct")
    splits = splits[splits.split_version == SPLIT_VERSION]
    if splits.participant_id.duplicated().any():
        raise ValueError(f"{path}: participant has multiple split assignments")
    if not splits.split_role.isin(["train_pool", "test"]).all():
        raise ValueError(f"{path}: unknown split role")
    rows = rows.merge(
        splits[["participant_id", "source_dataset", "split_role"]],
        on=["participant_id", "source_dataset"], how="left", validate="many_to_one",
    )
    if rows.split_role.isna().any():
        raise ValueError(f"{path}: reps without a frozen split assignment")
    for column in RAW_COLUMNS:
        rows[column] = pd.to_numeric(rows[column], errors="raise")
        if np.isinf(rows[column].to_numpy(dtype=float)).any():
            raise ValueError(f"{path}: infinite feature {column}")
    return _attach_movement_features(rows, path / "movement_features.parquet")


def _attach_movement_features(rows: pd.DataFrame, path: Path) -> pd.DataFrame:
    if not path.exists():
        return rows
    extra = pq.read_table(path).to_pandas()
    require_columns(extra, [*KEYS, *MOVEMENT_FEATURES, "movement_feature_version"], str(path))
    if set(extra.movement_feature_version) != {VERSION}:
        raise ValueError("unsupported movement feature version")
    if extra[KEYS].isna().any().any() or extra.duplicated(KEYS).any():
        raise ValueError("movement feature keys must be unique and non-null")
    if set(map(tuple, extra[KEYS].values)) != set(map(tuple, rows[KEYS].values)):
        raise ValueError("movement feature keys must match gold")
    for name in MOVEMENT_FEATURES:
        extra[name] = pd.to_numeric(extra[name], errors="raise")
        if np.isinf(extra[name].to_numpy(dtype=float)).any():
            raise ValueError(f"infinite movement feature {name}")
    return rows.merge(extra, on=KEYS, validate="one_to_one")


def prepare_references(rows: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Each person's first three correct reps are their references, used for calibration only.

    This stands in for a supervised setup session, where the person's three
    reference reps are checked before the app uses them. A labelled person with
    fewer than three correct reps is topped up with their earliest other reps,
    because inference always needs exactly three references.
    """
    rows = rows.sort_values(["participant_id", "exercise_id", *KEYS]).copy()
    rows["_not_correct"] = ~rows.label_correct.astype(bool)
    ranked = rows.sort_values(["participant_id", "exercise_id", "_not_correct", *KEYS], kind="stable")
    ordinal = ranked.groupby(["participant_id", "exercise_id"]).cumcount().reindex(rows.index)
    rows = rows.drop(columns="_not_correct")
    calibration = rows[ordinal < N_CALIBRATION_REPS].copy()
    evaluation = rows[ordinal >= N_CALIBRATION_REPS].copy()
    baselines = build_baselines(calibration.to_dict("records"))
    rebuilt = apply_baselines(evaluation.to_dict("records"), baselines)
    evaluation = pd.DataFrame(rebuilt, columns=evaluation.columns)
    # Gold already has these columns; insist on them rather than silently drop rebuilt values.
    require_columns(evaluation, FEATURES, "gold features")
    return evaluation, calibration


def _validate_rep(row: dict) -> None:
    required = [*KEYS, *RAW_COLUMNS, "participant_id", "exercise_id", "is_usable"]
    missing = set(required) - row.keys()
    if missing:
        raise ValueError(f"rep: missing columns {sorted(missing)}")
    if row["exercise_id"] != "sit_to_stand" or row["is_usable"] is not True:
        raise ValueError("rep and calibration must be usable sit_to_stand reps")
    if not row["participant_id"] or any(row[key] is None for key in KEYS):
        raise ValueError("rep identity must be non-null")
    for name in RAW_COLUMNS:
        value = row[name]
        if value is not None and not np.isfinite(float(value)):
            raise ValueError(f"{name}: use null for missing measurements")


def calibrated_rep(rep: dict, calibration: list[dict]) -> dict:
    """Prepare one future rep using three separate, same-person calibration reps."""
    if len(calibration) != N_CALIBRATION_REPS:
        raise ValueError("exactly three separate calibration reps are required")
    rows = [*calibration, rep]
    for row in rows:
        _validate_rep(row)
    if len({row["participant_id"] for row in rows}) != 1:
        raise ValueError("calibration must belong to the same participant")
    if len({tuple(row[key] for key in KEYS) for row in rows}) != N_CALIBRATION_REPS + 1:
        raise ValueError("calibration reps and scored rep must have distinct keys")
    if any(row["knee_rom_deg"] is None or row["knee_rom_deg"] < 1
           or row["rep_duration_ms"] is None or row["rep_duration_ms"] <= 0 for row in calibration):
        raise ValueError("calibration needs measurable knee range and positive duration")
    return apply_baselines([dict(rep)], build_baselines(calibration))[0]


def relative_movement(row: dict, calibration: list[dict]) -> dict:
    """Movement measurements minus the median of the same person's reference reps.

    A measurement without a finite value or reference observation becomes null.
    """
    out = dict(row)
    for name in MOVEMENT_FEATURES:
        observed = [float(r[name]) for r in calibration
                    if r.get(name) is not None and np.isfinite(float(r[name]))]
        value = row.get(name)
        finite_value = value is not None and np.isfinite(float(value))
        out[name] = float(value) - float(np.median(observed)) if observed and finite_value else None
    out.update(reference_shifts(row, calibration))
    return out


def relative_movement_frame(rows: pd.DataFrame, calibration: pd.DataFrame) -> pd.DataFrame:
    """relative_movement for many rows; each row uses its own participant's references."""
    names = [name for name in MOVEMENT_FEATURES if name in rows]
    rows = rows.copy()
    if not names:
        return rows
    medians = calibration.groupby("participant_id")[names].median()
    matched = medians.reindex(rows.participant_id).set_axis(rows.index)
    shifts = _shifts(rows[names], matched)
    rows[names] = rows[names].to_numpy(dtype=float) - matched.to_numpy(dtype=float)
    rows[list(SHIFT_FEATURES)] = shifts
    return rows


def reference_feature_values(calibration: list[dict]) -> dict:
    """Build a median feature profile for comparison, not a measured/scored rep.

    Use the canonical person-relative formulas for the original features and
    observed reference medians for optional movement measurements. Missing
    reference observations stay null.
    """
    profile = dict(calibration[0])
    for name in (*RAW_COLUMNS, *MOVEMENT_FEATURES):
        observed = [
            float(row[name]) for row in calibration
            if row.get(name) is not None and np.isfinite(float(row[name]))
        ]
        profile[name] = float(np.median(observed)) if observed else None
    return apply_baselines([profile], build_baselines(calibration))[0]
