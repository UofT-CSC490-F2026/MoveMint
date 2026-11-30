"""Frontend landmark sessions: land posted JSON, build silver, then inference-ready gold.

Stages (each also callable from Python, e.g. by the backend endpoint):
  land    validate one posted payload and store it unchanged under the landing base (bronze)
  silver  landing JSON -> <silver>/<run_id>/frontend/{recordings,pose_frames,rep_annotations}.parquet
  gold    silver run -> <gold>/<run_id>/{session_calibrations,session_rep_features,rep_baselines}.parquet
  run     silver then gold

Sessions are unlabeled: gold rows carry the model's input features, not labels, and
the training gold CLI skips this silver (segmentation=none, no rep annotations).
"""

import argparse
from collections import defaultdict
import json
import logging
from pathlib import Path
import posixpath

import numpy as np
import pyarrow as pa
import pyarrow.fs as fs
import pyarrow.parquet as pq
from .shared.arm_position import SCHEMA as ARM_POSITION_SCHEMA, compute_arm_position
from .shared.movement_features import SCHEMA as MOVEMENT_SCHEMA, compute_movement_features

from .adapters.frontend import FrontendSessionMapper, validate_payload
from .gold import _FRAME_COLUMNS, _exists, join_path, make_gold_run_id, read_silver
from .shared.calibration import CALIBRATION_CONSTANTS, apply_rotation, calibrate, reject_implausible
from .shared.config import LOCAL_CONFIG, FrontendConfig, PipelineConfig
from .shared.dataset_mapper import resolve_filesystem
from .shared.features import (
    FEATURE_CONSTANTS, N_CALIBRATION_REPS, apply_baselines, build_baselines, compute_rep_features,
)
from .shared.gold_schema import (
    BASELINE_VERSION, CALIBRATION_VERSION, EXERCISE_ALIASES, FEATURE_SET_VERSION, GOLD_SCHEMA_VERSION,
    REP_BASELINE_SCHEMA, SEGMENTATION_METHOD, SESSION_CALIBRATION_SCHEMA, SESSION_REP_FEATURES_SCHEMA,
)
from .shared.gold_validation import validate_baselines, validate_calibrations, validate_session_features
from .shared.rep_screen import NOT_IN_PLACE, SCREEN_CONSTANTS, aspect_ratio, stays_in_place
from .shared.segmentation import SEGMENTATION_CONSTANTS, segment_frames, standing_threshold
from .shared.abduction_live import segment_exercise, measure_exercise


LOGGER = logging.getLogger("movemint.frontend")
DATASET = "frontend"
GOLD_TABLES = ("session_calibrations", "session_rep_features", "rep_baselines")


def land_payload(data, landing_uri, *, filesystem=None):
    """Validate one posted session and store its bytes at <landing>/<participant_id>/<session_id>.json.

    data is the raw request body (bytes or str). Refuses to overwrite an existing session.
    """
    payload = json.loads(data)
    validate_payload(payload)
    filesystem, base = resolve_filesystem(landing_uri, filesystem)
    directory = join_path(filesystem, base, payload["participant_id"])
    path = join_path(filesystem, directory, f"{payload['session_id']}.json")
    if _exists(filesystem, path):
        raise FileExistsError(f"Session already landed: {path}")
    filesystem.create_dir(directory, recursive=True)
    with filesystem.open_output_stream(path) as stream:
        stream.write(data.encode("utf-8") if isinstance(data, str) else data)
    return path


def read_landing(locations, *, filesystem=None):
    """(path, size, payload) for each .json file under the given files or directories, sorted by path."""
    found = []
    for location in locations:
        location_fs, path = resolve_filesystem(location, filesystem)
        info = location_fs.get_file_info(path)
        if info.type == fs.FileType.NotFound:
            raise FileNotFoundError(f"{location}: not found")
        infos = ([info] if info.type == fs.FileType.File
                 else location_fs.get_file_info(fs.FileSelector(path, recursive=True)))
        for item in infos:
            if item.type == fs.FileType.File and item.path.endswith(".json"):
                with location_fs.open_input_stream(item.path) as stream:
                    payload = json.loads(stream.read())
                found.append((item.path, item.size, payload))
    return sorted(found, key=lambda item: item[0])


def run_silver(locations, silver_uri, *, filesystem=None, now=None):
    """Write one silver run for the landed sessions; return (run directory, table paths)."""
    landed = read_landing(locations, filesystem=filesystem)
    if not landed:
        raise ValueError(f"No session JSON found in {list(map(str, locations))}")
    run_id = make_gold_run_id([(path, size) for path, size, _ in landed], now, prefix="silver")
    if filesystem is not None:
        run_dir = join_path(filesystem, str(silver_uri), run_id)
    elif "://" in str(silver_uri):  # keep the scheme so the writer resolves the same filesystem
        run_dir = posixpath.join(str(silver_uri), run_id)
    else:
        run_dir = str(Path(silver_uri) / run_id)
    mapper = FrontendSessionMapper(payload for _, _, payload in landed)
    paths = mapper.write_parquet(config=PipelineConfig(input_uri=str(locations[0]), output_uri=run_dir),
                                 filesystem=filesystem)
    LOGGER.info("Silver: %d sessions -> %s", len(landed), run_dir)
    return run_dir, paths


def recording_rows(recording, frames, source, metadata, gold_run_id):
    """(calibration row, feature rows) for one session."""
    window = source.get("calibration") or {}
    frames, rejected = reject_implausible(frames)
    calibration = calibrate(frames, window.get("start_ms"), window.get("end_ms"))
    ok = calibration["calibration_status"] == "ok"
    rotated = apply_rotation(frames, calibration["rotation"])
    standing = [f for f in rotated if window and window["start_ms"] <= f["timestamp_ms"] < window["end_ms"]]
    if window:
        rotated = [frame for frame in rotated
                   if not window["start_ms"] <= frame["timestamp_ms"] < window["end_ms"]]
    exercise_id = EXERCISE_ALIASES.get(recording["exercise_id"])
    if exercise_id is None:
        raise ValueError(f"{recording['recording_id']}: unknown exercise_id {recording['exercise_id']!r}")
    segments = segment_exercise(rotated, exercise_id, standing_deg=standing_threshold(
        calibration["knee_stand_ref_deg"] if ok else None), calibration_frames=standing, side=source.get("side"))
    pose_model_version = f"{metadata['pose_model_version']}|silver_v{metadata['schema_version']}"
    aspect = aspect_ratio(source.get("client"))
    rows = []
    for rep_index, segment in enumerate(segments):
        rep = [frame for frame in rotated
               if segment["start_frame"] <= frame["frame_index"] < segment["end_frame"]]
        values = measure_exercise(rep, exercise_id, segment["start_ms"], segment["end_ms"])
        values.update(compute_movement_features(rep, segment["start_ms"], segment["end_ms"]))
        # Keep the row but flag it: walking to the camera is not a sit-to-stand.
        if stays_in_place(rep, aspect=aspect, standing_start=values["start_posture"] != "seated") is False:
            values.update(is_usable=False, exclusion_reason=NOT_IN_PLACE)

        values.update(compute_arm_position(rep, exercise_id))
        rows.append({
            "recording_id": recording["recording_id"],
            "rep_index": rep_index,
            **segment,
            "exercise_id": exercise_id,
            "participant_id": recording["participant_id"],
            "source_dataset": recording["source_dataset"],
            "sensor": metadata["sensor"],
            "camera_view": recording.get("camera_view"),
            **values,
            "knee_rom_ratio_to_baseline": None,
            "rep_duration_ratio_to_baseline": None,
            "knee_rom_pct_of_person_max": None,
            "trunk_lean_delta_deg": None,
            "knee_asymmetry_delta_deg": None,
            "segmentation_method": SEGMENTATION_METHOD,
            "calibration_status": calibration["calibration_status"],
            "camera_tilt_deg": calibration["camera_tilt_deg"],
            "feature_set_version": FEATURE_SET_VERSION,
            "pose_model_version": pose_model_version,
            "gold_run_id": gold_run_id,
        })
    calibration_row = {"recording_id": recording["recording_id"], "participant_id": recording["participant_id"],
                       **calibration, "frames_rejected_implausible": rejected, "rotation": [float(v) for v in np.asarray(calibration["rotation"]).ravel()],
                       "gold_run_id": gold_run_id}
    LOGGER.info("%s: calibration %s (tilt %s), %d implausible frames rejected, %d reps", recording["recording_id"],
                calibration["calibration_status"],
                "n/a" if calibration["camera_tilt_deg"] is None else f"{calibration['camera_tilt_deg']:.1f} deg",
                rejected, len(rows))
    return calibration_row, rows


def _baselines(feature_rows, previous_path, filesystem):
    """Keep each person's earlier complete baseline when supplied; build first-N-reps baselines for the rest.

    An earlier baseline with fewer than N_CALIBRATION_REPS reps is rebuilt from this run's reps
    rather than frozen incomplete.
    """
    previous = []
    if previous_path is not None:
        prev_fs, path = resolve_filesystem(previous_path, filesystem)
        previous = [row for row in pq.read_table(path, filesystem=prev_fs).to_pylist()
                    if row["baseline_version"] == BASELINE_VERSION and row["n_reps_used"] >= N_CALIBRATION_REPS]
    known = {(row["participant_id"], row["exercise_id"]) for row in previous}
    new = build_baselines([row for row in feature_rows
                           if (row["participant_id"], row["exercise_id"]) not in known])
    return previous + new


def run_gold(silver_run_dir, gold_uri, *, baselines=None, filesystem=None, now=None, measurements=None):
    """Write inference gold and update LATEST.

    An optional list receives raw feature dictionaries before baseline arithmetic
    or Arrow float32 serialization, for lossless incremental measurement caching.
    """
    in_fs, run_dir = resolve_filesystem(silver_run_dir, filesystem)
    tables, metadata, files = read_silver(in_fs, run_dir, DATASET,
                                          frame_columns=[*_FRAME_COLUMNS, "image_landmarks"])
    if metadata.get("source_dataset") != DATASET or "session_sources" not in metadata:
        raise ValueError(f"{run_dir}: not a frontend silver run")
    sources = json.loads(metadata["session_sources"])
    gold_run_id = make_gold_run_id(files, now, prefix="frontend-gold")

    frames = defaultdict(list)
    for frame in tables["pose_frames"].to_pylist():
        frames[frame["recording_id"]].append(frame)
    recordings = {row["recording_id"]: row for row in tables["recordings"].to_pylist()}
    calibrations, feature_rows = [], []
    for recording_id in sorted(recordings):
        calibration, rows = recording_rows(recordings[recording_id],
                                            sorted(frames[recording_id], key=lambda f: f["frame_index"]),
                                            sources[recording_id], metadata, gold_run_id)
        calibrations.append(calibration)
        feature_rows += rows
    if not feature_rows:
        LOGGER.warning("No reps were segmented in %s", run_dir)
    if measurements is not None:
        measurements.extend(dict(row) for row in feature_rows)
    baseline_rows = _baselines(feature_rows, baselines, filesystem)
    apply_baselines(feature_rows, baseline_rows)

    validate_calibrations(calibrations)
    validate_session_features([{name: row[name] for name in SESSION_REP_FEATURES_SCHEMA.names}
                               for row in feature_rows], recordings)
    validate_baselines(baseline_rows)

    provenance = {
        "gold_schema_version": GOLD_SCHEMA_VERSION,
        "gold_run_id": gold_run_id,
        "silver_input": str(silver_run_dir),
        "silver_schema_version": metadata["schema_version"],
        "pose_model_version": metadata["pose_model_version"],
        "feature_set_version": FEATURE_SET_VERSION,
        "segmentation_method": SEGMENTATION_METHOD,
        "calibration_version": CALIBRATION_VERSION,
        "baselines_source": "carried forward + first_n_reps" if baselines else "first_n_reps",
        **{f"feature_{key}": value for key, value in FEATURE_CONSTANTS.items()},
        **{f"segmentation_{key}": value for key, value in SEGMENTATION_CONSTANTS.items()},
        "segmentation_include_partial": "true",
        **{f"screen_{key}": value for key, value in SCREEN_CONSTANTS.items()},
        **{f"calibration_{key}": value for key, value in CALIBRATION_CONSTANTS.items()},
    }
    out_fs, output = resolve_filesystem(gold_uri, filesystem)
    outputs = {}
    for name, rows, schema in (("session_calibrations", calibrations, SESSION_CALIBRATION_SCHEMA),
                               ("movement_features", feature_rows, MOVEMENT_SCHEMA),
                               ("arm_positions", feature_rows, ARM_POSITION_SCHEMA),
                               ("session_rep_features", feature_rows, SESSION_REP_FEATURES_SCHEMA),
                               ("rep_baselines", baseline_rows, REP_BASELINE_SCHEMA)):
        table = pa.Table.from_pylist(rows, schema=schema)
        table.validate(full=True)
        merged = {**(schema.metadata or {}), **{k.encode(): v.encode() for k, v in provenance.items()}}
        outputs[name] = (join_path(out_fs, output, gold_run_id, f"{name}.parquet"),
                         table.replace_schema_metadata(merged))
    for path, _ in outputs.values():
        if _exists(out_fs, path):
            raise FileExistsError(f"Output already exists: {path}")
    out_fs.create_dir(join_path(out_fs, output, gold_run_id), recursive=True)
    for path, table in outputs.values():
        pq.write_table(table, path, filesystem=out_fs, compression="zstd")
    with out_fs.open_output_stream(join_path(out_fs, output, "LATEST")) as stream:
        stream.write(f"{gold_run_id}\n".encode("utf-8"))
    return {name: path for name, (path, _) in outputs.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Frontend landmark sessions -> silver -> inference gold.")
    parser.add_argument("--config", type=Path, default=LOCAL_CONFIG,
                        help="Settings file (defaults to data_pipeline/envs/.env.configs.local)")
    parser.add_argument("--env-only", action="store_true",
                        help="Read settings only from process environment variables")
    commands = parser.add_subparsers(dest="command", required=True)
    land = commands.add_parser("land", help="Validate posted session JSON files and store them in landing")
    land.add_argument("files", nargs="+", type=Path)
    land.add_argument("--landing", help="Landing base directory or URI")
    for name in ("silver", "run"):
        command = commands.add_parser(name, help="Landing -> silver" + (" -> gold" if name == "run" else ""))
        command.add_argument("inputs", nargs="*", help="Session files or directories (default: landing base)")
        command.add_argument("--silver-output", help="Silver output base directory or URI")
        if name == "run":
            command.add_argument("--output", help="Gold output base directory or URI")
            command.add_argument("--baselines", help="Earlier rep_baselines.parquet to compare people against")
    gold = commands.add_parser("gold", help="Silver run -> inference gold")
    gold.add_argument("silver_run", help="Silver run directory holding frontend/")
    gold.add_argument("--output", help="Gold output base directory or URI")
    gold.add_argument("--baselines", help="Earlier rep_baselines.parquet to compare people against")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        inputs = getattr(args, "inputs", None)
        overrides = {"FRONTEND_LANDING_URI": getattr(args, "landing", None) or (inputs[0] if inputs else None),
                     "FRONTEND_SILVER_URI": getattr(args, "silver_output", None),
                     "FRONTEND_GOLD_URI": getattr(args, "output", None)}
        config = FrontendConfig.load(None if args.env_only else args.config,
                                     overrides={key: value for key, value in overrides.items() if value})
        if args.command == "land":
            for path in args.files:
                LOGGER.info("Landed %s", land_payload(path.read_bytes(), config.landing_uri))
            return 0
        if args.command == "gold":
            silver_run = args.silver_run
        else:
            silver_run, _ = run_silver(args.inputs or [config.landing_uri], config.silver_uri)
            if args.command == "silver":
                return 0
        paths = run_gold(silver_run, config.gold_uri, baselines=args.baselines)
        for name, path in paths.items():
            LOGGER.info("Saved %s: %s", name, path)
    except Exception as exc:
        LOGGER.error("Frontend pipeline failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
