"""Demo backend: receive frontend sessions and run them through land -> silver -> gold.

Standard library only (no web framework). Run from the repository root:
    python -m data_pipeline.demo.server [--port 8490]
The Vite dev server (data_pipeline/demo/frontend) proxies /api here.

Endpoints:
  GET  /api/health          liveness
  POST /api/sessions        body = frontend payload JSON; returns a processing summary
  GET  /api/sessions        summaries processed since the server started (newest first)

Each upload measures only uncached or changed recordings, then rebuilds reference context from
active sessions. The response describes the new session.
Every summary is also written to <FRONTEND_GOLD_URI>/../debug/<session_id>.json for debugging.
Processing is serialized with a lock so run IDs and LATEST never race.
"""

import argparse
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import sys
import threading
import time
import traceback
import uuid
from urllib.parse import parse_qs, urlsplit

import pyarrow.parquet as pq

from data_pipeline.frontend import land_payload
from data_pipeline.shared.config import LOCAL_CONFIG, PROJECT_ROOT, FrontendConfig
from data_pipeline.demo.reference_store import ReferenceStore
from data_pipeline.demo.feedback_jobs import FeedbackJob
from data_pipeline.demo.processing_cache import SessionProcessingCache
from data_pipeline.adapters.frontend import ID_PATTERN


LOGGER = logging.getLogger("movemint.demo")
MAX_BODY_BYTES = 100 * 1024 * 1024
from data_pipeline.session_summary import REP_COLUMNS, _rounded, summarize


class Handler(BaseHTTPRequestHandler):
    server_version = "MoveMintDemo/0.1"

    def _send(self, status, body):
        data = json.dumps(body, indent=2, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        LOGGER.info("%s %s", self.address_string(), format % args)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/api/camera-logs":
            participant = parse_qs(url.query).get("participant_id", ["demo-user"])[0]
            try:
                return self._send(HTTPStatus.OK, self.server.camera_logs(participant))
            except ValueError as exc:
                return self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        if self.path == "/api/health":
            return self._send(HTTPStatus.OK, {"ok": True, "form_analysis": self.server.analysis.settings()
                                             if self.server.analysis else {"status": "unavailable"}})
        if self.path == "/api/sessions":
            return self._send(HTTPStatus.OK, list(reversed(self.server.summaries)))
        return self._send(HTTPStatus.NOT_FOUND, {"error": f"unknown path {self.path}"})

    def _stream_feedback(self, job):
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            for event in job.stream():
                self.wfile.write((json.dumps(event, allow_nan=False) + "\n").encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # The shared job continues and can be read by a later subscriber.

    def do_POST(self):
        url = urlsplit(self.path)
        if url.path not in ("/api/sessions", "/api/replays", "/api/feedback", "/api/references/reset"):
            return self._send(HTTPStatus.NOT_FOUND, {"error": f"unknown path {self.path}"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._send(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
        if not 0 < length <= MAX_BODY_BYTES:
            return self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": f"body must be 1..{MAX_BODY_BYTES} bytes"})
        body = self.rfile.read(length)
        if url.path == "/api/references/reset":
            status, response = self.server.reset_references(body)
        elif url.path == "/api/feedback":
            if parse_qs(url.query).get("stream", ["false"])[0] == "true":
                status, job = self.server.start_feedback(body)
                return self._stream_feedback(job) if status == HTTPStatus.OK else self._send(status, job)
            status, response = self.server.feedback(body)
        else:
            try:
                options = parse_qs(url.query)
                threshold = float(options.get("joint_flag_threshold", ["0.5"])[0])
                llm_value = options.get("llm", ["true"])[0]
                if not 0 <= threshold < float("inf") or llm_value not in ("true", "false"):
                    raise ValueError
            except ValueError:
                return self._send(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "Use a finite nonnegative joint_flag_threshold and llm=true or false"})
            operation = self.server.replay if url.path == "/api/replays" else self.server.process
            status, response = operation(body, joint_flag_threshold=threshold, llm=llm_value == "true")
        self._send(status, response)


class DemoServer(ThreadingHTTPServer):
    def __init__(self, address, config, *, model_path=None, analysis=None, replay_analysis=None):
        super().__init__(address, Handler)
        self.config = config
        self.lock = threading.Lock()
        self.feedback_jobs_lock = threading.Lock()
        self.feedback_jobs = {}
        self.analysis = analysis
        self.replay_analysis = replay_analysis
        if self.analysis is None:
            model_root = str(PROJECT_ROOT / "form-analysis-model")
            if model_root not in sys.path:
                sys.path.insert(0, model_root)
            try:
                from form_analysis.demo_integration import DEFAULT_MODEL_PATH, DemoAnalysis
                self.analysis = DemoAnalysis(model_path or DEFAULT_MODEL_PATH)
            except ImportError:
                LOGGER.warning("Form analysis dependencies unavailable; capture processing remains enabled")
        self.summaries = []
        self._feedback_runtimes = {getattr(analysis, "feedback_runtime", None)
                                   for analysis in (self.analysis, self.replay_analysis)} - {None}
        if self.analysis is not None and self.replay_analysis is not None:
            self.replay_analysis.feedback_runtime = self.analysis.feedback_runtime
        self.debug_dir = Path(config.gold_uri).parent / "debug"
        self.references = ReferenceStore(Path(config.gold_uri).parent / "reference-resets.json")
        self.processing_cache = SessionProcessingCache(Path(config.gold_uri).parent / ".processing-cache", config.gold_uri)

    def server_close(self):
        super().server_close()
        runtimes = self._feedback_runtimes | {getattr(self.replay_analysis, "feedback_runtime", None)} - {None}
        for runtime in runtimes:
            runtime.close()
        for job in self.feedback_jobs.values():
            job.thread.join()

    def camera_logs(self, participant):
        """List saved capture metadata; do not expose frames or accept file paths."""
        if not isinstance(participant, str) or not ID_PATTERN.fullmatch(participant):
            raise ValueError("Provide a valid participant ID")
        landing = Path(self.config.landing_uri).resolve()
        directory = (landing / participant).resolve()
        if not directory.is_relative_to(landing):
            raise ValueError("Invalid capture directory")
        logs = []
        for path in directory.glob("*.json"):
            if not path.resolve().is_relative_to(landing):
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                if payload["participant_id"] != participant or payload["session_id"] != path.stem:
                    continue
                datetime.fromisoformat(payload["captured_at"])
                logs.append({"session_id": payload["session_id"], "participant_id": participant,
                             "captured_at": payload["captured_at"], "camera_view": payload.get("camera_view"),
                             "frames": len(payload["frames"])})
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sorted(logs, key=lambda log: datetime.fromisoformat(log["captured_at"]).timestamp(), reverse=True)

    def replay(self, body, *, joint_flag_threshold=.5, llm=True):
        """Replay a saved log with the default sit-to-stand model and isolated references.

        GPT remains deferred to /api/feedback, matching the capture UI flow.
        Every replay gets a fresh result ID so a previous response is not reused.
        """
        try:
            request = json.loads(body)
            participant, session_id = request["participant_id"], request["session_id"]
            logs = self.camera_logs(participant)
            if not isinstance(session_id, str) or not ID_PATTERN.fullmatch(session_id):
                raise ValueError("Provide a valid saved session ID")
            if not any(log["session_id"] == session_id for log in logs):
                return HTTPStatus.NOT_FOUND, {"error": "Saved camera log not found"}
        except (ValueError, KeyError, TypeError):
            return HTTPStatus.BAD_REQUEST, {"error": "Provide a valid participant_id and saved session_id"}
        with self.lock:
            try:
                if self.replay_analysis is None:
                    from form_analysis.demo_integration import DemoAnalysis
                    from form_analysis.paths import DEFAULT_REPLAY_MODEL_PATH
                    self.replay_analysis = DemoAnalysis(
                        DEFAULT_REPLAY_MODEL_PATH,
                        feedback_runtime=getattr(self.analysis, "feedback_runtime", None),
                    )
                if self.replay_analysis.model is None:
                    return HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "Replay model is unavailable. Train or restore form-analysis-model/artifacts/kinecal-v4/model.joblib."}
                directory = Path(self.config.landing_uri) / participant
                path = directory / f"{session_id}.json"
                payload = json.loads(path.read_text(encoding="utf-8"))
                replay_id = "replay-" + uuid.uuid4().hex
                output = Path(self.config.gold_uri).parent / "replays" / replay_id
                # Use saved history from this view up to the selected capture.
                # Live reference reset state is deliberately not consulted.
                locations = [str(directory / f"{log['session_id']}.json") for log in logs
                             if log["camera_view"] == payload.get("camera_view")
                             and datetime.fromisoformat(log["captured_at"]).timestamp()
                             <= datetime.fromisoformat(payload["captured_at"]).timestamp()]
                started = time.perf_counter()
                silver, gold, sources, cache_timings, cache_info = self.processing_cache.process(
                    locations, path, gold_uri=output / "gold",
                )
                summary = summarize(payload, str(path), silver, gold,
                                    {**cache_timings, "replay": round(time.perf_counter()-started, 3)},
                                    analysis=self.replay_analysis, joint_flag_threshold=joint_flag_threshold,
                                    llm=llm, sources_override=sources)
                summary["processing_cache"] = cache_info
                summary.update(session_id=replay_id, replay_source_session_id=session_id,
                               replay_reference_policy="Saved earlier sessions from the same participant and camera view; live resets are not applied.")
                if llm:
                    # Replay is also a GPT integration test. If no adverse
                    # findings exist, permit a clearly labeled observation
                    # review without changing predictions or inventing flags.
                    summary["replay_feedback_mode"] = "measurements_when_unexplained"
                    for rep in summary["reps"]:
                        if rep["assessment"]["status"] == "assessed":
                            rep["assessment"]["feedback_mode"] = "observed_measurements"
                summary["paths"]["replay_output"] = str(output)
                self.summaries.append(summary)
                (output / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False), encoding="utf-8")
                return HTTPStatus.OK, summary
            except Exception:
                LOGGER.exception("Camera log replay failed")
                return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Camera log replay failed. Check the backend log for details."}

    def process(self, body, *, joint_flag_threshold=0.5, llm=True):
        stage, timings, landed = "land", {}, None
        requested = time.perf_counter()
        with self.lock:
            timings["processing_queue"] = round(time.perf_counter() - requested, 6)
            try:
                started = time.perf_counter()
                payload = json.loads(body)
                landed = land_payload(body, self.config.landing_uri)
                timings["land"] = round(time.perf_counter() - started, 3)
                stage, started = "silver", time.perf_counter()
                # Exclude pre-reset sessions without deleting recordings or historic outputs.
                locations = self.references.session_paths(Path(self.config.landing_uri), payload["participant_id"])
                silver_run, gold_paths, sources, cached_timings, cache_info = self.processing_cache.process(locations, landed)
                timings.update(cached_timings)
                stage = "assessment"
                started = time.perf_counter()
                summary = summarize(payload, landed, silver_run, gold_paths, timings, analysis=self.analysis,
                                    joint_flag_threshold=joint_flag_threshold, llm=llm, sources_override=sources)
                summary["processing_cache"] = cache_info
                timings["assessment"] = round(time.perf_counter() - started, 6)
                timings["processing_total"] = round(time.perf_counter() - requested, 6)
            except FileExistsError as exc:
                LOGGER.warning("Rejected at %s: %s", stage, exc)
                return HTTPStatus.CONFLICT, {"error": str(exc), "stage": stage}
            except ValueError as exc:
                LOGGER.warning("Rejected at %s: %s", stage, exc)
                return HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc), "stage": stage, "landed": landed}
            except Exception as exc:
                LOGGER.error("Failed at %s:\n%s", stage, traceback.format_exc())
                return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"{type(exc).__name__}: {exc}",
                                                          "stage": stage, "landed": landed}
            self.summaries.append(summary)
            self.debug_dir.mkdir(parents=True, exist_ok=True)
            (self.debug_dir / f"{summary['session_id']}.json").write_text(
                json.dumps(summary, indent=2, default=str), encoding="utf-8")
        cal, silver = summary["calibration"], summary["silver"]
        LOGGER.info("Session %s: %d/%d frames detected (%.1f fps), calibration %s (tilt %s), %d reps",
                    summary["session_id"], silver["frames_detected"], silver["frames_kept"],
                    silver["median_fps"] or 0, cal["calibration_status"], cal["camera_tilt_deg"],
                    len(summary["reps"]))
        return HTTPStatus.OK, summary

    def reset_references(self, body):
        """Reset all camera-view references for one participant, serialized with uploads."""
        try:
            participant = json.loads(body)["participant_id"]
            with self.lock:
                excluded = self.references.reset(Path(self.config.landing_uri), participant)
        except (ValueError, TypeError, KeyError):
            return HTTPStatus.BAD_REQUEST, {"error": "Provide a valid participant_id as entered in the capture form"}
        except OSError:
            return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Reference reset could not be saved. Please try again."}
        return HTTPStatus.OK, {"participant_id": participant, "reference_reps_used": 0,
                               "reference_reps_required": 3, "excluded_sessions": excluded,
                               "message": "References reset. The next three usable movement reps will establish new references."}

    def start_feedback(self, body):
        """Coordinate one job per stored session without locking across LLM calls."""
        try:
            request = json.loads(body)
            session_id = request["session_id"]
            if not isinstance(session_id, str):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            return HTTPStatus.BAD_REQUEST, {"error": "Provide a session_id for a processed session"}
        with self.feedback_jobs_lock:
            if session_id in self.feedback_jobs:
                return HTTPStatus.OK, self.feedback_jobs[session_id]
            summary = next((item for item in self.summaries if item["session_id"] == session_id), None)
            if summary is None:
                return HTTPStatus.NOT_FOUND, {"error": "Session not found on this server"}
            analysis = self.replay_analysis if "replay_source_session_id" in summary else self.analysis

            def publish(updated, persist):
                with self.feedback_jobs_lock:
                    for index, existing in enumerate(self.summaries):
                        if existing["session_id"] == session_id:
                            self.summaries[index] = updated
                            break
                if persist:
                    destination = (Path(updated["paths"]["replay_output"]) / "summary.json"
                                   if "replay_source_session_id" in updated else self.debug_dir / f"{session_id}.json")
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    temporary = destination.with_suffix(".tmp")
                    temporary.write_text(json.dumps(updated, indent=2, allow_nan=False), encoding="utf-8")
                    temporary.replace(destination)

            job = FeedbackJob(summary, analysis, publish)
            self.feedback_jobs[session_id] = job
        job.thread.start()
        return HTTPStatus.OK, job

    def feedback(self, body):
        """Keep the blocking JSON endpoint compatible with existing clients."""
        status, job = self.start_feedback(body)
        return (status, job.result()) if status == HTTPStatus.OK else (status, job)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8490)
    parser.add_argument("--config", type=Path, default=LOCAL_CONFIG)
    parser.add_argument("--form-model", type=Path, help="Trusted form-analysis-model model.joblib (defaults to artifacts/kinecal-v4/model.joblib)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = FrontendConfig.load(args.config)
    server = DemoServer((args.host, args.port), config, model_path=args.form_model)
    LOGGER.info("Listening on http://%s:%d (landing %s)", args.host, args.port, config.landing_uri)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
