"""Demo backend: receive frontend sessions and run them through land -> silver -> gold.

Standard library only (no web framework). Run from the repository root:
    python -m a2.demo.server [--port 8490]
The Vite dev server (a2/demo/frontend) proxies /api here.

Endpoints:
  GET  /api/health          liveness
  POST /api/sessions        body = frontend payload JSON; returns a processing summary
  GET  /api/sessions        summaries processed since the server started (newest first)

Each upload reprocesses all of that participant's landed sessions, so their baseline is always
their first usable reps across sessions in time order. The response describes the new session.
Every summary is also written to <FRONTEND_GOLD_URI>/../debug/<session_id>.json for debugging.
Processing is serialized with a lock so run IDs and LATEST never race.
"""

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import sys
import threading
import time
import traceback
from urllib.parse import parse_qs, urlsplit

import pyarrow.parquet as pq

from a2.pipelines.frontend import land_payload, run_gold, run_silver
from a2.pipelines.shared.config import LOCAL_CONFIG, PROJECT_ROOT, FrontendConfig
from a2.demo.reference_store import ReferenceStore


LOGGER = logging.getLogger("movemint.demo")
MAX_BODY_BYTES = 100 * 1024 * 1024
REP_COLUMNS = ("rep_index", "start_ms", "end_ms", "rep_duration_ms", "start_posture", "rise_duration_ms",
               "knee_angle_min_deg", "knee_angle_max_deg", "knee_rom_deg", "hip_rom_deg",
               "trunk_lean_max_deg", "pelvis_rise_m", "knee_asymmetry_max_deg", "signal_leg",
               "detection_rate", "is_usable", "exclusion_reason", "knee_rom_ratio_to_baseline",
               "trunk_lean_delta_deg", "rep_duration_ratio_to_baseline")


def _rounded(value):
    return round(value, 3) if isinstance(value, float) else value


def summarize(payload, landed, silver_run, gold_paths, timings, *, analysis=None,
              joint_flag_threshold=0.5, llm=True):
    """Plain-JSON view of what each stage produced for one session."""
    silver_dir = Path(silver_run) / "frontend"
    metadata = pq.read_schema(silver_dir / "recordings.parquet").metadata
    sources = json.loads(metadata[b"session_sources"])
    recording_id = next(rid for rid, source in sources.items() if source["session_id"] == payload["session_id"])
    source = sources[recording_id]
    recording = next(row for row in pq.read_table(silver_dir / "recordings.parquet").to_pylist()
                     if row["recording_id"] == recording_id)
    frames = pq.read_table(silver_dir / "pose_frames.parquet", columns=["timestamp_ms", "pose_detected"],
                           filters=[("recording_id", "=", recording_id)])
    times = frames["timestamp_ms"].to_pylist()
    detected = sum(frames["pose_detected"].to_pylist())
    intervals = sorted(b - a for a, b in zip(times, times[1:]))
    median_interval = intervals[len(intervals) // 2] if intervals else None
    calibration = next(row for row in pq.read_table(gold_paths["session_calibrations"]).to_pylist()
                       if row["recording_id"] == recording_id)
    reps = [row for row in pq.read_table(gold_paths["session_rep_features"]).to_pylist()
            if row["recording_id"] == recording_id]
    baselines = [row for row in pq.read_table(gold_paths["rep_baselines"]).to_pylist()
                 if row["participant_id"] == recording["participant_id"]]
    summary = {
        "session_id": payload["session_id"],
        "recording_id": recording["recording_id"],
        "participant_id": recording["participant_id"],
        "camera_view": recording.get("camera_view"),
        "timings_s": timings,
        "silver": {
            "frames_received": source["frames_received"],
            "frames_kept": recording["frame_count"],
            "frames_detected": detected,
            "detection_rate": round(detected / recording["frame_count"], 3) if recording["frame_count"] else 0,
            "frames_dropped_duplicate_time": source["frames_dropped_duplicate_time"],
            "frames_multi_or_no_pose": source["frames_multi_or_no_pose"],
            "frames_incomplete_landmarks": source["frames_incomplete_landmarks"],
            "duration_ms": recording["duration_ms"],
            "median_fps": round(1000 / median_interval, 1) if median_interval else None,
            "max_frame_gap_ms": intervals[-1] if intervals else None,
            "pose_model_version": metadata[b"pose_model_version"].decode(),
        },
        "calibration": {key: _rounded(value) for key, value in calibration.items()
                        if key not in ("rotation", "gold_run_id", "recording_id", "participant_id")},
        "reps": [{key: _rounded(rep[key]) for key in REP_COLUMNS} for rep in reps],
        "baseline": {key: _rounded(value) for key, value in baselines[0].items()} if baselines else None,
        "sessions_in_run": len(sources),
        "paths": {"landed": landed, "silver_run": str(silver_run), **gold_paths},
    }
    if analysis is not None:
        analysis.assess(summary, gold_paths, sources, joint_flag_threshold=joint_flag_threshold, llm=llm)
    else:
        summary["form_analysis"] = {"status": "unavailable", "error": "Form analysis dependencies are unavailable on this backend.",
                                    "reference_reps_required": 3, "reference_reps_used": 0,
                                    "joint_flag_threshold": joint_flag_threshold, "llm_enabled": llm}
        for rep in summary["reps"]:
            rep["assessment"] = {"status": "unavailable", "message": summary["form_analysis"]["error"]}
    return summary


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
        if self.path == "/api/health":
            return self._send(HTTPStatus.OK, {"ok": True, "form_analysis": self.server.analysis.settings()
                                             if self.server.analysis else {"status": "unavailable"}})
        if self.path == "/api/sessions":
            return self._send(HTTPStatus.OK, list(reversed(self.server.summaries)))
        return self._send(HTTPStatus.NOT_FOUND, {"error": f"unknown path {self.path}"})

    def do_POST(self):
        url = urlsplit(self.path)
        if url.path not in ("/api/sessions", "/api/feedback", "/api/references/reset"):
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
            status, response = self.server.process(body, joint_flag_threshold=threshold, llm=llm_value == "true")
        self._send(status, response)


class DemoServer(ThreadingHTTPServer):
    def __init__(self, address, config, *, model_path=None, analysis=None):
        super().__init__(address, Handler)
        self.config = config
        self.lock = threading.Lock()
        self.feedback_lock = threading.Lock()
        self.analysis = analysis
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
        self.debug_dir = Path(config.gold_uri).parent / "debug"
        self.references = ReferenceStore(Path(config.gold_uri).parent / "reference-resets.json")

    def process(self, body, *, joint_flag_threshold=0.5, llm=True):
        stage, timings, landed = "land", {}, None
        with self.lock:
            try:
                started = time.perf_counter()
                payload = json.loads(body)
                landed = land_payload(body, self.config.landing_uri)
                timings["land"] = round(time.perf_counter() - started, 3)
                stage, started = "silver", time.perf_counter()
                # Exclude pre-reset sessions without deleting recordings or historic outputs.
                locations = self.references.session_paths(Path(self.config.landing_uri), payload["participant_id"])
                silver_run, _ = run_silver(locations, self.config.silver_uri)
                timings["silver"] = round(time.perf_counter() - started, 3)
                stage, started = "gold", time.perf_counter()
                gold_paths = run_gold(silver_run, self.config.gold_uri)
                timings["gold"] = round(time.perf_counter() - started, 3)
                stage = "assessment"
                summary = summarize(payload, landed, silver_run, gold_paths, timings, analysis=self.analysis,
                                    joint_flag_threshold=joint_flag_threshold, llm=llm)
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

    def feedback(self, body):
        """Only stored predictions may reach the LLM; duplicate requests use cached feedback."""
        try:
            request = json.loads(body)
            session_id = request["session_id"]
            if not isinstance(session_id, str):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            return HTTPStatus.BAD_REQUEST, {"error": "Provide a session_id for a processed session"}
        # This lock is separate from capture processing, so API latency cannot block uploads.
        with self.feedback_lock:
            summary = next((item for item in self.summaries if item["session_id"] == session_id), None)
            if summary is None:
                return HTTPStatus.NOT_FOUND, {"error": "Session not found on this server"}
            if self.analysis is not None:
                self.analysis.complete_feedback(summary)
            (self.debug_dir / f"{session_id}.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
            return HTTPStatus.OK, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8490)
    parser.add_argument("--config", type=Path, default=LOCAL_CONFIG)
    parser.add_argument("--form-model", type=Path, help="Trusted form-analysis-model model.joblib (defaults to artifacts/initial/model.joblib)")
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
