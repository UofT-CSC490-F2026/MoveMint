"""Process complete recordings and temporary live snapshots through the shared pipeline."""

from http import HTTPStatus
import json
import logging
from pathlib import Path
import threading
import time
import traceback

from a2.pipelines.frontend import land_payload
from a2.pipelines.session_cache import SessionProcessingCache
from a2.pipelines.session_summary import summarize
from a2.pipelines.adapters.frontend import validate_payload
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
                                    reference_sessions=reference_sessions)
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

    def preview(self, body, *, history_sessions, reference_sessions):
        """Yield assessments, then validated coaching, without landing or saving a partial set.

        History uses the durable cache. Each changing snapshot and its derived tables
        are temporary, so live previews cannot poison a baseline or grow that cache.
        """
        payload = json.loads(body)
        validate_payload(payload)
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
                                    sources_override=sources, reference_sessions=reference_sessions)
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
