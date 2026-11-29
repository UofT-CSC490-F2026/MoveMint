"""Process complete recordings and temporary live snapshots through the shared pipeline.

delete_participant removes everything the pipeline stored for one person (account deletion).
"""

from http import HTTPStatus
import json
import logging
from pathlib import Path
import threading
import time
import shutil
import traceback

import pyarrow.fs as pafs
import pyarrow.parquet as pq

from data_pipeline.frontend import land_payload
from data_pipeline.gold import join_path
from data_pipeline.shared.dataset_mapper import resolve_filesystem
from data_pipeline.session_cache import SessionProcessingCache
from data_pipeline.session_summary import summarize
from data_pipeline.adapters.frontend import validate_payload
from tempfile import TemporaryDirectory

from .coaching import load_analysis


LOGGER = logging.getLogger("movemint.sessions")
MAX_BODY_BYTES = 100 * 1024 * 1024


class SessionProcessor:
    """Lands and processes uploaded sessions. One instance per app."""

    def __init__(self, config, *, analysis=None, model_path=None):
        self.config = config
        self.analysis = analysis if analysis is not None else load_analysis(model_path)
        self.cache = SessionProcessingCache(Path(config.gold_uri).parent / ".processing-cache", config.gold_uri)
        self.lock = threading.Lock()
        self.debug_dir = Path(config.gold_uri).parent / "debug"
        from .live_inference import LiveInference
        self.live_inference = LiveInference(self)

    def process(self, body, *, history_sessions=None, reference_sessions=None):
        """Returns (HTTPStatus, response body, payload) for one posted payload.

        payload is the parsed JSON when processing succeeded, otherwise None.
        """
        stage, timings, landed = "land", {}, None
        with self.lock:
            try:
                started = time.perf_counter()
                payload = json.loads(body)
                landed = land_payload(body, self.config.landing_uri)
                timings["land"] = round(time.perf_counter() - started, 3)
                stage = "processing"
                locations = self.history(landed, history_sessions)
                silver_run, gold_paths, sources, measured, counts = self.cache.process(
                    locations, landed, reference_sessions=reference_sessions)
                timings.update(measured)
                summary = summarize(payload, landed, silver_run, gold_paths, timings,
                                    analysis=self.analysis, llm=False, sources_override=sources,
                                    reference_sessions=reference_sessions,
                                    heuristic_baseline=self.live_inference.heuristic_baseline(payload, reference_sessions)
                                    if self.analysis is not None and getattr(self.analysis, "heuristics", None) is not None else None)
                summary["processing_cache"] = counts

            except FileExistsError as exc:
                LOGGER.warning("Rejected at %s: %s", stage, exc)
                return HTTPStatus.CONFLICT, {"error": str(exc), "stage": stage}, None
            except ValueError as exc:
                LOGGER.warning("Rejected at %s: %s", stage, exc)
                return HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc), "stage": stage, "landed": landed}, None
            except Exception as exc:
                LOGGER.error("Failed at %s:\n%s", stage, traceback.format_exc())
                return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"{type(exc).__name__}: {exc}",
                                                          "stage": stage, "landed": landed}, None
            self.debug_dir.mkdir(parents=True, exist_ok=True)
            (self.debug_dir / f"{summary['session_id']}.json").write_text(
                json.dumps(summary, indent=2, default=str), encoding="utf-8")
        cal, silver = summary["calibration"], summary["silver"]
        LOGGER.info("Session %s: %d/%d frames detected (%.1f fps), calibration %s (tilt %s), %d reps",
                    summary["session_id"], silver["frames_detected"], silver["frames_kept"],
                    silver["median_fps"] or 0, cal["calibration_status"], cal["camera_tilt_deg"],
                    len(summary["reps"]))
        return HTTPStatus.OK, summary, payload

    def history(self, current, session_ids=None):
        """Only server-selected recordings in this participant's directory."""
        paths = sorted(Path(current).parent.glob("*.json"))
        if session_ids is not None:
            paths = [path for path in paths if path.stem in session_ids]
        return sorted(set([str(path) for path in paths] + [str(current)]))

    def close(self):
        if self.analysis is not None:
            self.analysis.feedback_runtime.close()

    def preview(self, body, *, history_sessions, reference_sessions, validated_payload=None):
        """Yield assessments, then validated coaching, without landing or saving a partial set.

        History uses the durable cache. Each changing snapshot and its derived tables
        are temporary, so live previews cannot poison a baseline or grow that cache.
        """
        payload = validated_payload if validated_payload is not None else json.loads(body)
        if validated_payload is None:
            validate_payload(payload)
        if self.analysis is not None and self.analysis.fast_live_enabled:
            summary = self.live_inference.preview(payload, reference_sessions=reference_sessions)
            LOGGER.info("Fast coaching: session=%s frames=%d new_status=%s reps=%s timings=%s",
                        payload["session_id"], len(payload["frames"]), summary["attempt_status"],
                        [r["assessment"]["status"] for r in summary["reps"]], summary["timings_s"])
            yield {"type": "snapshot", "summary": summary}
            latest = summary["reps"][-1] if summary["reps"] else None
            if latest is not None and "heuristic_feedback" in latest["assessment"]:
                yield {"type": "rep_feedback", "rep_index": latest["rep_index"],
                       "feedback": latest["assessment"]["heuristic_feedback"]}
            yield {"type": "complete", "summary": summary}
            return
        with TemporaryDirectory(prefix="movemint-coaching-") as directory:
            root = Path(directory)
            current = land_payload(body, str(root / "landing"))
            history_path = Path(self.config.landing_uri) / payload["participant_id"] / (payload["session_id"] + ".json")
            history = [path for path in self.history(history_path, history_sessions)
                       if Path(path).is_file() and Path(path).stem != payload["session_id"]]
            started = time.perf_counter()
            with self.lock:
                transient = SessionProcessingCache(root / "cache", root / "gold", version=self.cache.version)
                silver, gold, sources, timings, counts = self.cache.process(
                    [*history, current], current, gold_uri=root / "gold", current_cache=transient,
                    reference_sessions=reference_sessions)
                summary = summarize(payload, current, silver, gold, timings, analysis=self.analysis,
                                    sources_override=sources, reference_sessions=reference_sessions,
                                    heuristic_baseline=self.live_inference.heuristic_baseline(payload, reference_sessions)
                                    if self.analysis is not None and getattr(self.analysis, "heuristics", None) is not None else None)
            summary.pop("paths", None)  # temporary files are private and expire with this request
            summary["processing_cache"] = counts
            summary["timings_s"]["assessment"] = round(time.perf_counter() - started, 6)
            LOGGER.info("Coaching assessment ready: session=%s reps=%d elapsed=%.3fs model=%s references=%s",
                        payload["session_id"], len(summary["reps"]), summary["timings_s"]["assessment"],
                        summary.get("form_analysis", {}).get("status"),
                        summary.get("form_analysis", {}).get("reference_reps_used"))
            # A snapshot contains past reps too. Only coach the latest completed attempt;
            # old cues must never queue behind the movement the person is doing now.
            latest = summary["reps"][-1] if summary["reps"] else None
            for rep in summary["reps"]:
                if rep is not latest:
                    rep.get("assessment", {}).pop("llm_feedback", None)
                    rep.get("assessment", {}).pop("heuristic_feedback", None)
            yield {"type": "snapshot", "summary": summary}
            if self.analysis is not None:
                for update in self.analysis.iter_feedback(summary):
                    elapsed = round(time.perf_counter() - started, 6)
                    feedback = update["feedback"]
                    http_statuses = [response["status"] for response in
                                     feedback.get("telemetry", {}).get("http_responses", [])]
                    LOGGER.info("Coaching cue: session=%s rep=%s status=%s elapsed=%.3fs http_statuses=%s",
                                payload["session_id"], update["rep_index"], feedback.get("status"), elapsed,
                                http_statuses)
                    if feedback.get("status") == "error":
                        LOGGER.warning("Coaching cue unavailable: %s", feedback.get("message", "Unknown feedback error"))
                    summary["timings_s"].setdefault("feedback_first_result", elapsed)
                    yield {"type": "rep_feedback", **update, "elapsed_s": elapsed}
            summary["timings_s"]["feedback_total"] = round(time.perf_counter() - started, 6)
            yield {"type": "complete", "summary": summary}

    def delete_participant(self, participant_id, session_ids=()):
        """Remove every file the pipeline holds for one person: <landing>/<participant_id>/, their
        processing-cache entries, each silver and gold run made only from their sessions, and the debug
        summaries of session_ids.

        Each cache entry and upload run holds only one person's sessions, so whole entries and runs are
        removed. A run that also holds someone else (made by hand with the pipeline CLI) is left and
        logged. Safe to repeat: a retry after a failure carries on where it stopped. Returns how many
        files/folders were removed.
        """
        if not participant_id or "/" in participant_id or "\\" in participant_id or participant_id in (".", ".."):
            raise ValueError(f"unsafe participant id {participant_id!r}")
        stored_id = f"frontend:{participant_id}"  # how silver and gold rows name them (adapters/frontend.py)
        removed = 0
        with self.lock:
            filesystem, base = resolve_filesystem(self.config.landing_uri)
            removed += _delete_dir(filesystem, join_path(filesystem, base, participant_id))
            # Cache entries: <cache>/<digest>/<attempt>/silver/<run>/frontend/recordings.parquet
            for entry in sorted(path for path in self.cache.root.glob("*") if path.is_dir()):
                owners = set()
                for table in entry.rglob("recordings.parquet"):
                    owners |= _participants(pafs.LocalFileSystem(), str(table))
                if owners == {stored_id}:
                    shutil.rmtree(entry)
                    removed += 1
                elif stored_id in owners:
                    LOGGER.warning("%s holds other people too, so it was kept", entry)
            for uri, table in ((self.config.silver_uri, ("frontend", "recordings.parquet")),
                               (self.config.gold_uri, ("session_calibrations.parquet",))):
                filesystem, base = resolve_filesystem(uri)
                for run_dir in _run_dirs(filesystem, base):
                    owners = _participants(filesystem, join_path(filesystem, run_dir, *table))
                    if owners == {stored_id}:
                        removed += _delete_dir(filesystem, run_dir)
                    elif stored_id in owners:
                        LOGGER.warning("%s holds other people too, so it was kept", run_dir)
            for session_id in session_ids:
                debug = self.debug_dir / f"{Path(session_id).name}.json"
                if debug.is_file():
                    debug.unlink()
                    removed += 1
        LOGGER.info("Deleted %d stored items for a closed account", removed)
        return removed


def _run_dirs(filesystem, base):
    infos = filesystem.get_file_info(pafs.FileSelector(base, allow_not_found=True))
    return [info.path for info in infos if info.type == pafs.FileType.Directory]


def _participants(filesystem, path):
    """The participant ids in one run's table, or an empty set when the run has no such table."""
    if filesystem.get_file_info(path).type != pafs.FileType.File:
        return set()
    return set(pq.read_table(path, columns=["participant_id"], filesystem=filesystem)["participant_id"].to_pylist())


def _delete_dir(filesystem, path):
    if filesystem.get_file_info(path).type == pafs.FileType.NotFound:
        return 0
    filesystem.delete_dir(path)
    return 1
