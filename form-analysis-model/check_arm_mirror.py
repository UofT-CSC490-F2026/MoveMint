"""Audit arm mirror invariance on real silver skeletons and a trusted local model.

Recomputes features from the original and reflected skeletons, including every
person's three reference repetitions. Does not augment data, retrain, change
splits or modify inference. Real-data heuristics need a standing calibration;
their mirror behavior is covered separately by calibrated synthetic tests.
"""

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import joblib
import numpy as np
import pyarrow.parquet as pq

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

from data_pipeline.shared.arm_features import ARM_FEATURES, arm_measurements
from data_pipeline.shared.mirror import mirror_world_landmarks
from form_analysis.exercise_model import ExerciseFormModel, split_references


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def audit(silver, gold, model_path):
    model = joblib.load(model_path)
    if not isinstance(model, ExerciseFormModel) or model.exercise_id != "shoulder_abduction":
        raise ValueError("Expected a trusted shoulder-abduction ExerciseFormModel artifact")
    table = pq.read_table(gold / "movement_features.parquet").to_pandas()
    table = table[table.exercise_id == "shoulder_abduction"].copy()
    if table.empty:
        raise ValueError("Gold has no shoulder repetitions")
    recordings = pq.read_table(silver / "recordings.parquet").to_pylist()
    recording_ids = {r["recording_id"] for r in recordings if r["exercise_id"] == "shoulder_abduction"}
    if not set(table.recording_id) <= recording_ids:
        raise ValueError("Silver does not cover the gold shoulder recordings")
    frames = defaultdict(list)
    for f in pq.read_table(silver / "pose_frames.parquet",
                           columns=["recording_id", "frame_index", "timestamp_ms", "pose_detected", "world_landmarks"],
                           filters=[("recording_id", "in", sorted(recording_ids))]).to_pylist():
        frames[f["recording_id"]].append(f)
    for recording in frames.values():
        recording.sort(key=lambda f: f["frame_index"])
    stats = {"rows": len(table), "usable_rows": int(table.is_usable.sum()), "features_compared": 0,
             "side_reversals": 0, "unmeasurable_pairs": 0, "predictions_compared": 0,
             "heldout_predictions_compared": 0, "maximum_feature_delta": dict.fromkeys(ARM_FEATURES, 0.),
             "maximum_probability_delta": 0., "verdict_mismatches": 0, "cause_mismatches": 0,
             "coverage_mismatches": 0, "side_mismatches": 0, "missing_feature_mismatches": 0,
             "maximum_gold_feature_delta": 0.}
    measured = {}
    for row in table.to_dict("records"):
        window = [f for f in frames[row["recording_id"]] if row["start_frame"] <= f["frame_index"] < row["end_frame"]]
        mirrored = [{**f, "world_landmarks": mirror_world_landmarks(f["world_landmarks"])} for f in window]
        a, side, fraction = arm_measurements(window)
        b, flipped, coverage = arm_measurements(mirrored)
        stats["coverage_mismatches"] += fraction != coverage
        if side is None:
            stats["unmeasurable_pairs"] += 1
            stats["side_mismatches"] += flipped is not None
        else:
            reverse = "right" if side == "left" else "left"
            stats["side_mismatches"] += flipped != reverse
            stats["side_reversals"] += flipped == reverse
        for name in ARM_FEATURES:
            if a[name] is None or b[name] is None:
                stats["missing_feature_mismatches"] += (a[name] is None) != (b[name] is None)
                continue
            stats["features_compared"] += 1
            stats["maximum_feature_delta"][name] = max(stats["maximum_feature_delta"][name], abs(a[name] - b[name]))
            stored = row[name]
            if stored is not None and np.isfinite(stored):
                stats["maximum_gold_feature_delta"] = max(stats["maximum_gold_feature_delta"], abs(a[name] - stored))
        measured[(row["recording_id"], row["rep_index"])] = (a, b)
    usable = table[table.is_usable & table.label_correct.notna()]
    refs, others = split_references(usable)
    splits = pq.read_table(gold / "participant_splits.parquet").to_pylist()
    test_people = {r["participant_id"] for r in splits if r["exercise_id"] == model.exercise_id and r["split_role"] == "test"}
    for person, reference in refs.groupby("participant_id"):
        if len(reference) != 3:
            continue
        pairs = [measured[(r.recording_id, r.rep_index)] for r in reference.itertuples()]
        original_refs, mirrored_refs = [p[0] for p in pairs], [p[1] for p in pairs]
        for r in others[others.participant_id == person].itertuples():
            a, b = measured[(r.recording_id, r.rep_index)]
            if any(a[k] is None or b[k] is None for k in ARM_FEATURES):
                continue
            original, reflected = model.predict(a, original_refs), model.predict(b, mirrored_refs)
            stats["predictions_compared"] += 1
            stats["heldout_predictions_compared"] += person in test_people
            stats["maximum_probability_delta"] = max(stats["maximum_probability_delta"], abs(original["probability"] - reflected["probability"]))
            stats["verdict_mismatches"] += original["incorrect"] != reflected["incorrect"]
            stats["cause_mismatches"] += original["cause"] != reflected["cause"]
    stats["passed"] = bool(stats["predictions_compared"] and stats["heldout_predictions_compared"]
                           and max(stats["maximum_feature_delta"].values()) <= 1e-8
                           and stats["maximum_probability_delta"] <= 1e-12
                           and stats["maximum_gold_feature_delta"] <= 2e-4
                           and not any(stats[k] for k in ("verdict_mismatches", "cause_mismatches", "coverage_mismatches",
                                                         "side_mismatches", "missing_feature_mismatches")))
    return {"created_at": datetime.now(timezone.utc).isoformat(), "exercise_id": model.exercise_id,
            "reflection": "world X negation and all anatomical left/right joint IDs exchanged",
            "model_sha256": sha256(model_path),
            "gold_sha256": {name: sha256(gold / name) for name in ("movement_features.parquet", "participant_splits.parquet")},
            "silver_sha256": {name: sha256(silver / name) for name in ("recordings.parquet", "pose_frames.parquet")},
            **stats}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--silver", type=Path, required=True, help="Canonical silver folder containing pose_frames.parquet")
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True, help="Trusted local model.joblib")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.silver, args.gold, args.model)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
