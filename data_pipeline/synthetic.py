"""Synthetic faulty sit-to-stand reps made by perturbing correct reps' signals.

Each synthetic rep starts from one real, correct, non-calibration rep. Its knee, hip,
trunk-lean, height and asymmetry signals are changed to show exactly one known fault,
then measured again with the canonical gold feature code (features_from_signals).
Feature values are never edited directly (A2 build guide, Step 12; tag a2-final).

Rows come out in gold rep_features shape with the person-relative features left NULL:
consumers rebuild them from the person's real calibration reps with build_baselines /
apply_baselines. Extra columns: label_source="synthetic", synthetic_fault, magnitude,
source_rep_id, source_recording_id, source_rep_index, synthetic_version.

Synthetic reps are training data or a diagnostic for joint flags. They must never be
scored as real evaluation reps, and never be used as calibration.

    python -m data_pipeline.synthetic --output data/synthetic/synth.parquet
"""

import argparse
from collections import defaultdict
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.shared.config import PROJECT_ROOT as ROOT
from data_pipeline.shared.features import (
    N_CALIBRATION_REPS, features_from_signals, rep_signals,
)


LOGGER = logging.getLogger("movemint.augment")
SYNTHETIC_VERSION = "synth_v1"
# Magnitude ranges from the A2 build guide, Step 12. Units: knee/hip excursion kept (fraction),
# time kept (fraction), degrees added at the deepest bend.
FAULT_RANGES = {
    "too_shallow": (0.55, 0.80),
    "too_fast": (0.40, 0.65),
    "trunk_lean": (15.0, 30.0),
    "asymmetry": (10.0, 20.0),
}
FAULTS = tuple(FAULT_RANGES)
RELATIVE_FEATURES = (
    "knee_rom_ratio_to_baseline", "rep_duration_ratio_to_baseline", "knee_rom_pct_of_person_max",
    "trunk_lean_delta_deg", "knee_asymmetry_delta_deg",
)
KEYS = ["recording_id", "rep_index"]
FRAME_COLUMNS = ["recording_id", "frame_index", "timestamp_ms", "pose_detected", "world_landmarks"]


def bend_weight(signals, t):
    """0 at full extension, 1 at the deepest knee bend, sampled at times t."""
    tk, knee, _ = signals["knee"]
    if len(knee) < 2 or knee.max() - knee.min() <= 0:
        return np.zeros(len(t))
    bend = (knee.max() - np.interp(t, tk, knee)) / (knee.max() - knee.min())
    return np.clip(bend, 0.0, 1.0)


def perturb_signals(signals, fault, magnitude):
    """(new signals, duration scale) showing one fault; the input is not modified."""
    if fault not in FAULT_RANGES:
        raise ValueError(f"unknown fault {fault!r}")
    out = {name: (t.copy(), y.copy(), resampled) for name, (t, y, resampled) in signals.items()}
    scale = 1.0

    def shrink_toward_max(name, keep):
        t, y, resampled = out[name]
        if len(y):
            out[name] = (t, y.max() - (y.max() - y) * keep, resampled)

    if fault == "too_shallow":
        # Less bend: knee and hip excursion and pelvis travel shrink toward standing.
        for name in ("knee", "hip", "height"):
            shrink_toward_max(name, magnitude)
    elif fault == "too_fast":
        # Same movement in less time; every signal shares the rep's start time.
        starts = [t[0] for t, y, _ in out.values() if len(t)]
        if starts:
            t0 = min(starts)
            out = {name: (t0 + (t - t0) * magnitude, y, r) for name, (t, y, r) in out.items()}
        scale = magnitude
    elif fault == "trunk_lean":
        # Chest tips forward most at the deepest bend; the shoulder-hip-knee angle closes with it.
        t, lean, resampled = out["lean"]
        out["lean"] = (t, lean + magnitude * bend_weight(signals, t), resampled)
        t, hip, resampled = out["hip"]
        out["hip"] = (t, hip - magnitude * bend_weight(signals, t), resampled)
    elif fault == "asymmetry":
        # One knee bends `magnitude` degrees less at the bottom; the two-leg mean moves by half.
        if "asymmetry" not in out:
            raise ValueError("asymmetry needs a two-leg rep")
        t, asym, resampled = out["asymmetry"]
        out["asymmetry"] = (t, asym + magnitude * bend_weight(signals, t), resampled)
        t, knee, resampled = out["knee"]
        out["knee"] = (t, knee + magnitude / 2 * bend_weight(signals, t), resampled)
    return out, scale


def synthesize(source_row, signals, fault, magnitude, copy_index):
    """One gold-shaped synthetic row from a correct source rep and its signals."""
    changed, scale = perturb_signals(signals, fault, magnitude)
    duration_ms = int(round(source_row["rep_duration_ms"] * scale))
    row = dict(source_row)
    row.update(features_from_signals(changed, duration_ms))
    row.update({name: None for name in RELATIVE_FEATURES})
    source_id = f"{source_row['recording_id']}#{source_row['rep_index']}"
    row.update(
        recording_id=f"synthetic:{fault}:{copy_index}:{source_row['recording_id']}",
        rep_duration_ms=duration_ms,
        label_correct=False, label_source="synthetic", label_reviewed=False,
        synthetic_fault=fault, magnitude=float(magnitude), source_rep_id=source_id,
        source_recording_id=source_row["recording_id"], source_rep_index=int(source_row["rep_index"]),
        synthetic_version=SYNTHETIC_VERSION,
    )
    return row


def ai_participants(rows, manifest):
    """Participants whose videos the curated manifest marks as AI-generated."""
    if manifest is None or not Path(manifest).exists():
        return set()
    sources = json.loads(Path(manifest).read_text(encoding="utf-8"))["sources"]
    videos = [s["video_id"] for s in sources if s.get("ai_generated")]
    hit = rows.recording_id.map(lambda name: any(name.startswith(f"youtube:{v}_") for v in videos))
    return set(rows.loc[hit, "participant_id"])


def select_sources(rows, splits, *, roles=("train_pool",), datasets=None, manifest=None):
    """Correct reps eligible as sources, and the calibration reps they must never be.

    Eligibility mirrors form-analysis-model training: usable, not an AI-generated
    participant, and dataset-labelled, assumed normal (KINECAL) or reviewed. The first N_CALIBRATION_REPS eligible reps
    per person in (recording_id, rep_index) order are calibration and are never perturbed.
    """
    if rows.label_source.eq("synthetic").any():
        raise ValueError("source gold rows must be real reps")
    rows = rows.merge(splits[["participant_id", "source_dataset", "split_role"]],
                      on=["participant_id", "source_dataset"], how="left", validate="many_to_one")
    eligible = rows[rows.is_usable.astype(bool) & ~rows.participant_id.isin(ai_participants(rows, manifest))]
    eligible = eligible[eligible.label_source.isin(["dataset", "assumed_normal"])
                        | eligible.label_reviewed.eq(True)]
    eligible = eligible.sort_values(["participant_id", "exercise_id", *KEYS])
    ordinal = eligible.groupby(["participant_id", "exercise_id"]).cumcount()
    calibration = eligible[ordinal < N_CALIBRATION_REPS]
    sources = eligible[(ordinal >= N_CALIBRATION_REPS) & eligible.label_correct.astype(bool)
                       & eligible.split_role.isin(roles)]
    if datasets:
        sources = sources[sources.source_dataset.isin(datasets)]
    return sources.drop(columns="split_role"), calibration.drop(columns="split_role")


def load_rep_signals(silver_base, keys):
    """{(recording_id, rep_index): signals} for the requested reps, from silver tables."""
    wanted = defaultdict(set)
    for recording_id, rep_index in keys:
        wanted[recording_id].add(rep_index)
    found = {}
    for folder in sorted(Path(silver_base).iterdir()):
        if not (folder / "rep_annotations.parquet").exists():
            continue
        annotations = [a for a in pq.read_table(folder / "rep_annotations.parquet").to_pylist()
                       if a["rep_index"] in wanted.get(a["recording_id"], ())]
        if not annotations:
            continue
        recordings = sorted({a["recording_id"] for a in annotations})
        table = pq.read_table(folder / "pose_frames.parquet", columns=FRAME_COLUMNS,
                              filters=[("recording_id", "in", recordings)])
        frames = defaultdict(list)
        for frame in table.to_pylist():
            frames[frame["recording_id"]].append(frame)
        for items in frames.values():
            items.sort(key=lambda frame: frame["frame_index"])
        for a in annotations:
            window = [f for f in frames[a["recording_id"]] if a["start_frame"] <= f["frame_index"] < a["end_frame"]]
            found[(a["recording_id"], a["rep_index"])] = rep_signals(window)[0]
    missing = set(keys) - set(found)
    if missing:
        raise ValueError(f"{len(missing)} source reps have no silver frames, e.g. {sorted(missing)[0]}")
    return found


def generate(sources, signals, *, seed=490, per_fault=2, faults=FAULTS):
    """per_fault synthetic reps per fault per source rep, magnitudes drawn uniformly."""
    rng = np.random.default_rng(seed)
    out = []
    for _, source in sources.sort_values(KEYS).iterrows():
        rep_signals_ = signals[(source.recording_id, source.rep_index)]
        for fault in faults:
            low, high = FAULT_RANGES[fault]
            magnitudes = rng.uniform(low, high, size=per_fault)  # drawn even if skipped: stable stream
            if fault == "asymmetry" and "asymmetry" not in rep_signals_:
                continue  # one-leg (side view) reps have no asymmetry signal
            for copy_index, magnitude in enumerate(magnitudes):
                out.append(synthesize(source.to_dict(), rep_signals_, fault, magnitude, copy_index))
    return pd.DataFrame(out)


def run(gold_run, silver_base, output, *, seed=490, per_fault=2, faults=FAULTS,
        roles=("train_pool",), datasets=None, manifest=None):
    if Path(output).exists():
        raise ValueError(f"{output}: refusing to overwrite")
    rows = pq.read_table(Path(gold_run) / "rep_features.parquet").to_pandas()
    splits = pq.read_table(Path(gold_run) / "participant_splits.parquet").to_pandas()
    sources, _ = select_sources(rows, splits, roles=roles, datasets=datasets, manifest=manifest)
    keys = list(zip(sources.recording_id, sources.rep_index))
    synthetic = generate(sources, load_rep_signals(silver_base, keys), seed=seed,
                         per_fault=per_fault, faults=faults)
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    metadata = {"synthetic_version": SYNTHETIC_VERSION, "seed": str(seed), "per_fault": str(per_fault),
                "roles": ",".join(roles), "gold_run": Path(gold_run).name,
                "fault_ranges": json.dumps(FAULT_RANGES)}
    table = pa.Table.from_pandas(synthetic, preserve_index=False)
    table = table.replace_schema_metadata({**(table.schema.metadata or {}), **metadata})
    pq.write_table(table, output)
    return sources, synthetic


def summary(sources, synthetic):
    """Median change in raw measurements from each source rep, per fault."""
    columns = ["knee_rom_deg", "hip_rom_deg", "rep_duration_ms", "trunk_lean_max_deg",
               "knee_asymmetry_max_deg", "knee_peak_velocity_norm"]
    base = sources.assign(source_rep_id=sources.recording_id + "#" + sources.rep_index.astype(str))
    merged = synthetic.merge(base[["source_rep_id", *columns]], on="source_rep_id", suffixes=("", "_src"))
    lines = ["| fault | n | " + " | ".join(f"Δ {c}" for c in columns) + " |",
             "|---|---:|" + "---:|" * len(columns)]
    for fault, group in merged.groupby("synthetic_fault"):
        deltas = [np.nanmedian(group[c].astype(float) - group[f"{c}_src"].astype(float)) for c in columns]
        lines.append(f"| {fault} | {len(group)} | " + " | ".join(f"{d:+.2f}" for d in deltas) + " |")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    gold = ROOT / "data/gold"
    parser.add_argument("--gold-run", type=Path)
    parser.add_argument("--silver", type=Path, default=ROOT / "data/sample-clean-data")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=490)
    parser.add_argument("--per-fault", type=int, default=2)
    parser.add_argument("--faults", nargs="+", default=list(FAULTS), choices=FAULTS)
    parser.add_argument("--roles", nargs="+", default=["train_pool"], choices=["train_pool", "test"],
                        help="split roles to draw source reps from; include test only for flag diagnostics")
    parser.add_argument("--datasets", nargs="+", help="source datasets (default: all)")
    parser.add_argument("--manifest", type=Path, default=ROOT / "data/sample-raw-data/manifests/youtube.json")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    gold_run = args.gold_run or gold / (gold / "LATEST").read_text(encoding="utf-8").strip()
    sources, synthetic = run(gold_run, args.silver, args.output, seed=args.seed, per_fault=args.per_fault,
                             faults=tuple(args.faults), roles=tuple(args.roles), datasets=args.datasets,
                             manifest=args.manifest)
    LOGGER.info("%d synthetic reps from %d eligible source reps -> %s", len(synthetic), len(sources), args.output)
    print(summary(sources, synthetic))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
