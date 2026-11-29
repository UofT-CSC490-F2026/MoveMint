"""Cache per-recording measurements; rebuild small context tables for each upload.

Keys include recording contents and pipeline source versions. Reference reset
state is applied by the caller's active paths, never frozen in cached features.
"""

from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.frontend import run_gold, run_silver
from data_pipeline.shared.features import apply_baselines, build_baselines
from data_pipeline.shared.gold_schema import REP_BASELINE_SCHEMA, SESSION_CALIBRATION_SCHEMA, SESSION_REP_FEATURES_SCHEMA
from data_pipeline.shared.gold_validation import validate_baselines, validate_calibrations, validate_session_features
from data_pipeline.shared.movement_features import SCHEMA as MOVEMENT_SCHEMA
from data_pipeline.shared.arm_position import SCHEMA as ARM_POSITION_SCHEMA


def pipeline_version():
    root = Path(__file__).resolve().parent
    digest = sha256(Path(__file__).read_bytes())
    for path in sorted(root.rglob("*.py")):
        if "tests" not in path.relative_to(root).parts:
            digest.update(str(path.relative_to(root)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


class SessionProcessingCache:
    def __init__(self, root, gold_uri, *, version=None):
        self.root = Path(root).resolve()
        self.gold_uri = Path(gold_uri)
        self.version = version or pipeline_version()

    def _recording(self, location, timings, counts):
        started = perf_counter()
        path = Path(location).resolve()
        digest = sha256(self.version.encode() + str(path).encode() + path.read_bytes()).hexdigest()
        directory = self.root / digest
        manifest_path = directory / "entry.json"
        entry = None
        if manifest_path.exists():
            try:
                candidate = json.loads(manifest_path.read_text(encoding="utf-8"))
                outputs = [candidate["silver"] + f"/frontend/{name}.parquet"
                           for name in ("recordings", "pose_frames", "rep_annotations")]
                outputs += list(candidate["gold"].values())
                outputs.append(candidate["measurements"])
                if candidate["version"] == self.version and all(
                    Path(output).resolve().is_relative_to(directory) and Path(output).is_file() for output in outputs
                ):
                    entry = candidate
            except (ValueError, KeyError, TypeError):
                pass
        timings["cache_lookup"] += perf_counter() - started
        if entry is not None:
            counts["hits"] += 1
            return entry
        counts["misses"] += 1
        # A fresh attempt directory also recovers from partially written cache entries.
        attempt = directory / uuid4().hex
        started = perf_counter()
        silver, _ = run_silver([str(path)], str(attempt / "silver"))
        timings["silver"] += perf_counter() - started
        started = perf_counter()
        measurements = []
        gold = run_gold(silver, str(attempt / "gold"), measurements=measurements)
        raw_path = attempt / "measurements.parquet"
        raw_rows = [{name: row[name] for name in SESSION_REP_FEATURES_SCHEMA.names} for row in measurements]
        raw_table = pa.Table.from_pylist(raw_rows) if raw_rows else pa.table({"recording_id": pa.array([], type=pa.string())})
        pq.write_table(raw_table, raw_path, compression="zstd")
        timings["gold"] += perf_counter() - started
        entry = {"version": self.version, "silver": silver, "gold": gold, "measurements": str(raw_path)}
        temporary = directory / "entry.tmp"
        temporary.write_text(json.dumps(entry), encoding="utf-8")
        temporary.replace(manifest_path)
        return entry

    def process(self, locations, current, *, gold_uri=None, current_cache=None, reference_sessions=None):
        gold_uri = Path(gold_uri) if gold_uri is not None else self.gold_uri
        timings = dict.fromkeys(("cache_lookup", "silver", "gold"), 0.)
        counts = {"hits": 0, "misses": 0, "version": self.version}
        current = Path(current).resolve()
        entries = {str(Path(path).resolve()):
                   (current_cache or self)._recording(path, timings, counts)
                   if Path(path).resolve() == current else self._recording(path, timings, counts)
                   for path in locations}
        current_entry = entries[str(Path(current).resolve())]
        started = perf_counter()
        tables = {name: [] for name in ("session_calibrations", "session_rep_features", "movement_features", "arm_positions")}
        sources, recordings, versions = {}, {}, set()
        for entry in entries.values():
            recording_table = pq.read_table(Path(entry["silver"]) / "frontend/recordings.parquet")
            metadata = recording_table.schema.metadata
            versions.add(metadata[b"pose_model_version"])
            sources.update(json.loads(metadata[b"session_sources"]))
            recordings.update({row["recording_id"]: row for row in recording_table.to_pylist()})
            for name in tables:
                path = entry["measurements"] if name == "session_rep_features" else entry["gold"][name]
                tables[name].extend(pq.read_table(path).to_pylist())
        if len(versions) != 1:
            raise ValueError("All active frontend sessions must share one pose model version")
        baseline_rows = tables["session_rep_features"]
        if reference_sessions is not None:
            baseline_rows = [row for row in baseline_rows
                             if sources[row["recording_id"]]["session_id"] in reference_sessions]
        baselines = build_baselines(baseline_rows)
        apply_baselines(tables["session_rep_features"], baselines)
        validate_baselines(baselines)
        validate_calibrations(tables["session_calibrations"])
        validate_session_features(tables["session_rep_features"], recordings)
        run_id = "frontend-gold-" + uuid4().hex
        output = gold_uri / run_id
        output.mkdir(parents=True, exist_ok=False)
        paths = {}
        for name, rows, schema in (
            ("session_calibrations", tables["session_calibrations"], SESSION_CALIBRATION_SCHEMA),
            ("session_rep_features", tables["session_rep_features"], SESSION_REP_FEATURES_SCHEMA),
            ("movement_features", tables["movement_features"], MOVEMENT_SCHEMA),
            ("arm_positions", tables["arm_positions"], ARM_POSITION_SCHEMA),
            ("rep_baselines", baselines, REP_BASELINE_SCHEMA),
        ):
            if "gold_run_id" in schema.names:
                for row in rows:
                    row["gold_run_id"] = run_id
            original = pq.read_schema(current_entry["gold"][name]).metadata or {}
            metadata = {**original, b"gold_run_id": run_id.encode(), b"processing_cache_version": self.version.encode(),
                        b"baselines_source": b"first_n_reps"}
            table = pa.Table.from_pylist(rows, schema=schema).replace_schema_metadata(metadata)
            table.validate(full=True)
            path = output / f"{name}.parquet"
            pq.write_table(table, path, compression="zstd")
            paths[name] = str(path)
        temporary = gold_uri / "LATEST.tmp"
        temporary.write_text(run_id + "\n", encoding="utf-8")
        temporary.replace(gold_uri / "LATEST")
        timings["gold"] += perf_counter() - started
        return current_entry["silver"], paths, sources, {key: round(value, 6) for key, value in timings.items()}, counts
