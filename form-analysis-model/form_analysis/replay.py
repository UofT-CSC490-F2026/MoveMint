"""Reprocess saved landmark payloads in isolation, without GPT requests."""

import argparse
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timezone
import json
import logging
from pathlib import Path

import pyarrow.parquet as pq

from data_pipeline.demo.server import summarize
from data_pipeline.frontend import land_payload, run_gold, run_silver

from .contracts import rep_key
from .demo_integration import DemoAnalysis
from .joint_flags import DEFAULT_JOINT_FLAG_THRESHOLD
from .paths import DEFAULT_REPLAY_MODEL_PATH, PACKAGE_ROOT
from .references import select_references
from .session_data import load_session_features
from .storage import write_json


def _read_payloads(inputs: Sequence[Path]) -> list[dict]:
    paths = sorted({
        path.resolve()
        for location in inputs
        for path in (location.rglob("*.json") if location.is_dir() else [location])
    })
    payloads = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    if not payloads or any(not isinstance(payload, dict) or "frames" not in payload for payload in payloads):
        raise ValueError(
            "Replay requires original landmark session payloads, not per-rep summaries. "
            "Use data/frontend/landing/<participant>/."
        )
    if len({payload["session_id"] for payload in payloads}) != len(payloads):
        raise ValueError("Replay session IDs must be unique")
    return payloads


def _export_rep_inputs(
    summary: dict, rows_by_key: dict, references: list[dict], output: Path
) -> None:
    for rep in summary["reps"]:
        if rep["assessment"]["status"] != "assessed":
            continue
        directory = output / "inputs" / summary["session_id"]
        directory.mkdir(parents=True, exist_ok=True)
        write_json(directory / f"rep-{rep['rep_index']}.json", {
            "rep": rows_by_key[(summary["recording_id"], rep["rep_index"])],
            "calibration": references,
        })


def replay(
    inputs: Sequence[Path],
    output: Path,
    model: Path,
    threshold: float = DEFAULT_JOINT_FLAG_THRESHOLD,
) -> dict:
    """Rebuild isolated features, assessments and reusable prediction inputs."""
    if output.exists():
        raise ValueError(f"Refusing to overwrite {output}")
    analysis = DemoAnalysis(model)
    if analysis.model is None:
        raise ValueError(analysis.error)
    payloads = _read_payloads(inputs)
    output.mkdir(parents=True)
    landed = [
        land_payload(json.dumps(payload).encode(), str(output / "landing"))
        for payload in payloads
    ]
    silver, _ = run_silver(landed, str(output / "silver"))
    gold = run_gold(silver, str(output / "gold"))
    schema = pq.read_schema(Path(silver) / "frontend/recordings.parquet")
    sources = json.loads(schema.metadata[b"session_sources"])
    rows = load_session_features(gold)
    rows_by_key = {rep_key(row): row for row in rows}
    statuses = Counter()
    for payload, path in zip(payloads, landed):
        summary = summarize(
            payload, path, silver, gold, {}, analysis=analysis,
            joint_flag_threshold=threshold, llm=False,
        )
        write_json(output / f"{payload['session_id']}.json", summary)
        statuses.update(rep["assessment"]["status"] for rep in summary["reps"])
        references = select_references(
            rows, sources, summary["participant_id"], summary["camera_view"]
        )
        _export_rep_inputs(summary, rows_by_key, references, output)

    report = {
        "model": str(model.resolve()),
        "sessions": len(payloads),
        "rep_statuses": dict(statuses),
        "references": "First three eligible reps per participant and camera view in supplied sessions; live reference resets are not applied.",
        "gold_paths": gold,
    }
    write_json(output / "replay-report.json", report)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="Saved session JSON files or a participant's landing directory")
    parser.add_argument("--model", type=Path, default=DEFAULT_REPLAY_MODEL_PATH)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--joint-flag-threshold", type=float, default=DEFAULT_JOINT_FLAG_THRESHOLD)
    args = parser.parse_args(argv)
    output = args.output or (
        PACKAGE_ROOT / "artifacts/replay-runs"
        / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    )
    try:
        report = replay(args.inputs, output, args.model, args.joint_flag_threshold)
    except (ValueError, OSError, KeyError, TypeError) as error:
        logging.error("%s", error)
        return 1
    print(json.dumps(report, indent=2))
    return 0
