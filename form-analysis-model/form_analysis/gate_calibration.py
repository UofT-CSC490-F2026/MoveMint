"""Fit a gate around a frozen classifier, with separate normal calibration people."""

import argparse
from dataclasses import replace
import json
from pathlib import Path

import joblib
import numpy as np

from .acceptance_gate import AcceptanceGate, DEFAULT_NOISE_FLOORS, GateConfig
from .artifacts import load_model
from .data import FEATURES, load_gold, prepare_references, relative_movement_frame
from .evaluation import gate_diagnostics, predictions, source_metrics
from .paths import DEFAULT_MANIFEST, DEFAULT_MODEL_PATH
from .storage import sha256, write_json
from .training import eligible_rows


def calibrate_model(model_path: Path, gold_run: Path, output: Path, *, calibration_participants,
                    referral_budget=.1, config=GateConfig(), manifest=DEFAULT_MANIFEST):
    """Calibrate only on approved, classifier-accepted training-pool normal reps.

    Calibration participants never supply gate reference rows. Frozen test rows
    are evaluated once after calibration; they do not select limits or features.
    The base classifier is loaded and reused without fitting or refitting.
    """
    if output.exists():
        raise ValueError("refusing to overwrite an existing calibration run")
    base = load_model(model_path)
    eligible, _ = eligible_rows(load_gold(gold_run), manifest)
    rows, references = prepare_references(eligible)
    if base.movement_reference == "person_relative":
        rows = relative_movement_frame(rows, references)
    missing = set(base.input_features) - set(rows.columns)
    if missing:
        raise ValueError(f"gold run is missing model inputs: {sorted(missing)}")
    # Match the model's required core signals. Optional features remain missing,
    # and are handled by each gate's coverage diagnostics.
    required = [f for f in FEATURES[:5] if f in base.input_features]
    rows = rows[np.isfinite(rows[required].to_numpy(dtype=float)).all(axis=1)].copy()
    if set(base.input_features) - set(FEATURES):
        if "movement_feature_version" not in rows:
            raise ValueError("expanded model needs a movement sidecar")
        from data_pipeline.shared.movement_features import VERSION
        if not rows.movement_feature_version.eq(base.model_input_version).all() or base.model_input_version != VERSION:
            raise ValueError("movement feature version does not match the frozen model")
    pool = rows[rows.split_role == "train_pool"]
    test = rows[rows.split_role == "test"]
    people = set(calibration_participants)
    if not people or not people <= set(pool.participant_id):
        raise ValueError("all calibration participants must have eligible train_pool reps")
    fitting = pool[~pool.participant_id.isin(people)]
    calibration = pool[pool.participant_id.isin(people)]
    approved = calibration.label_correct.astype(bool) & ~calibration.label_source.isin(["synthetic", "assumed_normal"])
    calibration = calibration[approved]
    if not people <= set(calibration.participant_id):
        raise ValueError("each calibration participant needs approved correct reps")
    gate = AcceptanceGate.fit(fitting, base.input_features, config)
    # The budget controls *additional* referrals, conditional on classifier pass.
    baseline_calibration = predictions(base.estimator, calibration, threshold=base.threshold)
    calibration = calibration.loc[baseline_calibration.predicted_correct]
    if not people <= set(calibration.participant_id):
        raise ValueError("each calibration participant needs classifier-accepted approved reps")
    budget = gate.calibrate_budget(calibration, referral_budget=referral_budget)
    candidate = replace(base, acceptance_gate=gate)
    before = predictions(base.estimator, test, threshold=base.threshold) if not test.empty else None
    after = predictions(base.estimator, test, gate=gate, threshold=base.threshold) if not test.empty else None
    report = {"base_model": str(model_path), "base_model_sha256": sha256(model_path),
              "gold_run": str(gold_run), "classifier_refitted": False,
              "input_sha256": {p.name: sha256(p) for p in (
                  gold_run / "rep_features.parquet", gold_run / "participant_splits.parquet",
                  gold_run / "movement_features.parquet") if p.exists()},
              "gate_fitting_participants": sorted(set(gate.participants)),
              "calibration": budget, "acceptance_gate": gate.summary(),
              "test_participants": sorted(test.participant_id.unique().tolist()),
              "classifier_only_test": {} if before is None else source_metrics(before),
              "gate_referral_test": {} if after is None else source_metrics(after),
              "gate_diagnostics_test": {} if after is None else {
                  str(source): gate_diagnostics(group) for source, group in after.groupby("source_dataset")},
              "notes": ["Calibration rate is an empirical budget on approved calibration reps, not a guarantee on new users.",
                        "Gate referrals are measured before heuristic resolution; they are not confirmed form errors.",
                        "Noise floors are prototype tolerances. Use independent webcam participants/sessions for evaluation."]}
    output.mkdir(parents=True, exist_ok=False)
    joblib.dump(candidate, output / "model.joblib")
    write_json(output / "report.json", report)
    predictions(base.estimator, calibration, gate=gate, threshold=base.threshold).to_csv(output / "calibration.csv", index=False)
    if after is not None:
        after.to_csv(output / "test.csv", index=False)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL_PATH)
    parser.add_argument("--gold-run", type=Path, required=True,
                        help="gold data with approved normal webcam reps and frozen train_pool/test roles")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--calibration-participants", nargs="+", required=True,
                        help="train_pool participant IDs reserved for budget calibration, excluded from gate fitting")
    parser.add_argument("--referral-budget", type=float, default=.1)
    parser.add_argument("--gate-features", nargs="+")
    parser.add_argument("--gate-noise-floors", type=Path)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args(argv)
    try:
        floors = dict(DEFAULT_NOISE_FLOORS)
        if args.gate_noise_floors:
            floors.update(json.loads(args.gate_noise_floors.read_text(encoding="utf-8")))
        config = GateConfig(features=None if args.gate_features is None else tuple(args.gate_features),
                            noise_floors=tuple(floors.items()))
        report = calibrate_model(args.model, args.gold_run, args.output,
                                 calibration_participants=args.calibration_participants,
                                 referral_budget=args.referral_budget, config=config, manifest=args.manifest)
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Frozen classifier plus calibrated gate: {args.output}; calibration referrals: "
          f"{report['calibration']['observed_referral_rate']:.1%}")
    return 0
