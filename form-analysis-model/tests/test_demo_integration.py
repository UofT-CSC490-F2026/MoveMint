"""Verify demo reference separation, deferred feedback and real capture processing."""

from copy import deepcopy
from http import HTTPStatus
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pyarrow as pa
import pyarrow.parquet as pq

from form_analysis.data import ROOT
from form_analysis.demo_integration import DemoAnalysis
from form_analysis.llm_feedback import FeedbackError

sys.path.insert(0, str(ROOT))
from a2.demo.server import DemoServer
from a2.demo.reference_store import ReferenceStore
from a2.pipelines.shared.config import FrontendConfig
from a2.pipelines.frontend import land_payload
from a2.pipelines.tests.frontend_fixtures import session_payload


class FakeModel:
    def __init__(self):
        self.calls = []

    def predict(self, row, references, **kwargs):
        self.calls.append((deepcopy(row), deepcopy(references), kwargs))
        return {"status": "assessed", "predicted_correct": False,
                "probability_correct": 0.2, "message": "Flagged rep", "flagged_joint_ids": [],
                "flagged_joint_groups": [], "unlocalized_flags": []}


def row(recording, index, *, view="front", participant="p", usable=True):
    return {"recording_id": recording, "rep_index": index, "start_ms": 1000 * index,
            "participant_id": participant, "camera_view": view, "is_usable": usable,
            "calibration_status": "ok", "knee_rom_deg": 80.12345, "rep_duration_ms": 2000,
            "trunk_lean_max_deg": 20.0, "knee_peak_velocity_norm": 2.0}


class DemoIntegrationTests(unittest.TestCase):
    def test_shallow_camera_attempt_reaches_feedback_despite_classifier_pass(self):
        from form_analysis.model import FormModel

        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            config = FrontendConfig(str(base / "landing"), str(base / "silver"), str(base / "gold"))
            land_payload(json.dumps(session_payload(3, fps=15)), config.landing_uri)
            with patch("a2.pipelines.tests.frontend_fixtures.SEATED_BEND", 45.):
                shallow = session_payload(2, fps=15, session_id="shallow-attempt",
                                          captured_at="2026-10-24T14:00:00Z")
            estimator = Mock()
            estimator.predict_proba.return_value = np.array([[.01, .99]])
            generated = []
            def feedback(prediction):
                generated.append(prediction)
                return {"status": "generated", "summary": "Try lowering back toward the chair comfortably."}
            analysis = DemoAnalysis(model=FormModel("boosted_trees", estimator), feedback_generator=feedback)
            server = DemoServer(("127.0.0.1", 0), config, analysis=analysis)
            try:
                status, result = server.process(json.dumps(shallow).encode())
                self.assertEqual(status, HTTPStatus.OK, result)
                self.assertEqual(len(result["reps"]), 2)
                self.assertEqual(result["form_analysis"]["reference_reps_used"], 3)
                for rep in result["reps"]:
                    assessment = rep["assessment"]
                    self.assertTrue(assessment["predicted_correct"])
                    self.assertTrue(assessment["needs_review"])
                    self.assertEqual(assessment["movement_findings"][0]["issue"], "shallower_knee_bend")
                    self.assertEqual(assessment["llm_feedback"]["status"], "pending")
                server.feedback(json.dumps({"session_id": shallow["session_id"]}).encode())
                self.assertEqual(len(generated), 2)
                self.assertTrue(all(p["movement_findings"] for p in generated))
            finally:
                server.server_close()

    def test_camera_log_replay_isolated_references_and_deferred_feedback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = FrontendConfig(str(root / "landing"), str(root / "silver"), str(root / "gold"))
            generated = []
            def feedback(prediction):
                generated.append(prediction)
                return {"status": "generated", "summary": "Replay feedback.", "feedback": []}
            analysis = DemoAnalysis(model=FakeModel(), feedback_generator=feedback)
            server = DemoServer(("127.0.0.1", 0), config, analysis=DemoAnalysis(model=FakeModel()), replay_analysis=analysis)
            try:
                payload = session_payload(5, fps=15)
                landed = Path(land_payload(json.dumps(payload), config.landing_uri))
                original = landed.read_bytes()
                server.references.reset(Path(config.landing_uri), payload["participant_id"])
                reset_state = server.references.path.read_bytes()
                logs = server.camera_logs(payload["participant_id"])
                self.assertEqual(logs[0]["session_id"], payload["session_id"])
                self.assertNotIn("world", logs[0])
                with self.assertRaises(ValueError):
                    server.camera_logs("../bad")
                body = json.dumps({"participant_id": payload["participant_id"], "session_id": payload["session_id"]}).encode()
                status, result = server.replay(body, joint_flag_threshold=.3)
                self.assertEqual(status, HTTPStatus.OK, result)
                self.assertNotEqual(result["session_id"], payload["session_id"])
                self.assertEqual(result["replay_source_session_id"], payload["session_id"])
                self.assertEqual(result["form_analysis"]["reference_reps_used"], 3)
                self.assertEqual(result["reps"][-1]["assessment"]["llm_feedback"]["status"], "pending")
                self.assertEqual(result["reps"][-1]["assessment"]["feedback_mode"], "observed_measurements")
                self.assertEqual(len(generated), 0)
                request = json.dumps({"session_id": result["session_id"]}).encode()
                self.assertEqual(server.feedback(request)[0], HTTPStatus.OK)
                self.assertEqual(len(generated), 2)
                server.feedback(request)
                self.assertEqual(len(generated), 2)
                saved = json.loads((Path(result["paths"]["replay_output"]) / "summary.json").read_text())
                self.assertEqual(saved["reps"][-1]["assessment"]["llm_feedback"]["status"], "generated")
                self.assertEqual(landed.read_bytes(), original)
                self.assertEqual(server.references.path.read_bytes(), reset_state)
                status, second = server.replay(body, llm=False)
                self.assertEqual(status, HTTPStatus.OK)
                self.assertNotEqual(second["session_id"], result["session_id"])
                self.assertNotIn("llm_feedback", second["reps"][-1]["assessment"])
                self.assertNotIn("feedback_mode", second["reps"][-1]["assessment"])
                self.assertEqual(server.replay(b'{}')[0], HTTPStatus.BAD_REQUEST)
                missing = json.dumps({"participant_id": "user-1", "session_id": "missing"}).encode()
                self.assertEqual(server.replay(missing)[0], HTTPStatus.NOT_FOUND)
            finally:
                server.server_close()

    def assess(self, rows, *, sources=None, llm=True):
        model = FakeModel()
        analysis = DemoAnalysis(model=model)
        sources = sources or {rid: {"captured_at": "2026-11-22T14:00:00Z"} for rid in {r["recording_id"] for r in rows}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "features.parquet"
            pq.write_table(pa.Table.from_pylist(rows), path)
            summary = {"recording_id": "current", "participant_id": "p",
                       "reps": [{"rep_index": r["rep_index"]} for r in rows if r["recording_id"] == "current"]}
            analysis.assess(summary, {"session_rep_features": str(path)}, sources, joint_flag_threshold=1.25, llm=llm)
        return summary, model

    def test_disjoint_chronological_references_and_full_precision(self):
        rows = [row("current", index) for index in range(3)] + [row("past", index) for index in range(2)]
        summary, model = self.assess(rows, sources={"current": {"captured_at": "2026-11-22T15:00:00Z"},
                                                  "past": {"captured_at": "2026-11-22T14:00:00Z"}})
        self.assertEqual(summary["reps"][0]["assessment"]["status"], "calibration_reference")
        self.assertEqual(len(model.calls), 2)
        for scored, references, kwargs in model.calls:
            self.assertEqual([(r["recording_id"], r["rep_index"]) for r in references],
                             [("past", 0), ("past", 1), ("current", 0)])
            self.assertNotIn((scored["recording_id"], scored["rep_index"]),
                             [(r["recording_id"], r["rep_index"]) for r in references])
            self.assertEqual(scored["knee_rom_deg"], 80.12345)
            self.assertEqual(kwargs["joint_flag_threshold"], 1.25)

    def test_other_people_views_and_unreliable_reps_do_not_supply_references(self):
        rows = [row("current", 0), row("current", 1, usable=False),
                row("side", 0, view="side"), row("other", 0, participant="other")]
        summary, model = self.assess(rows)
        self.assertEqual(summary["form_analysis"]["reference_reps_used"], 1)
        self.assertEqual(summary["reps"][1]["assessment"]["status"], "insufficient_data")
        self.assertEqual(model.calls, [])

    def test_llm_opt_out_and_deferred_cached_failures(self):
        rows = [row("current", index) for index in range(4)]
        summary, _ = self.assess(rows, llm=False)
        self.assertNotIn("llm_feedback", summary["reps"][-1]["assessment"])
        summary, _ = self.assess(rows)
        self.assertEqual(summary["reps"][-1]["assessment"]["llm_feedback"]["status"], "pending")
        calls = []
        def fail(prediction):
            calls.append(prediction)
            raise FeedbackError("Key not configured")
        analysis = DemoAnalysis(model=FakeModel(), feedback_generator=fail)
        analysis.complete_feedback(summary)
        analysis.complete_feedback(summary)
        self.assertEqual(len(calls), 1)
        self.assertEqual(summary["reps"][-1]["assessment"]["llm_feedback"]["status"], "error")
        self.assertEqual(summary["reps"][-1]["assessment"]["predicted_correct"], False)

    def test_missing_model_is_nonfatal(self):
        with tempfile.TemporaryDirectory() as directory:
            analysis = DemoAnalysis(Path(directory) / "missing.joblib")
            self.assertEqual(analysis.settings()["status"], "unavailable")

    def test_reset_is_persistent_scoped_and_preserves_recordings(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            landing = base / "landing"
            for participant in ("alice", "bob"):
                (landing / participant).mkdir(parents=True)
                (landing / participant / "old.json").write_text("{}", encoding="utf-8")
            store = ReferenceStore(base / "reference-resets.json")
            self.assertEqual(store.reset(landing, "alice"), 1)
            self.assertTrue((landing / "alice/old.json").exists())
            self.assertEqual(store.session_paths(landing, "alice"), [])
            self.assertEqual(len(store.session_paths(landing, "bob")), 1)
            (landing / "alice/new.json").write_text("{}", encoding="utf-8")
            restored = ReferenceStore(store.path)
            self.assertEqual(restored.session_paths(landing, "alice"), [str(landing / "alice/new.json")])
            for invalid in ("../alice", "", None):
                with self.assertRaises(ValueError):
                    restored.reset(landing, invalid)

    def test_reset_starts_new_movement_references_on_next_upload(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            config = FrontendConfig(str(base / "landing"), str(base / "silver"), str(base / "gold"))
            model = FakeModel()
            server = DemoServer(("127.0.0.1", 0), config, analysis=DemoAnalysis(model=model))
            try:
                first = session_payload(4, fps=15, session_id="before-reset")
                status, _ = server.process(json.dumps(first).encode(), llm=False)
                self.assertEqual(status, HTTPStatus.OK)
                self.assertEqual(len(model.calls), 1)
                status, response = server.reset_references(b'{"participant_id":"user-1"}')
                self.assertEqual(status, HTTPStatus.OK)
                self.assertEqual(response["reference_reps_used"], 0)
                second = session_payload(3, fps=15, session_id="after-reset", captured_at="2026-10-24T14:00:00Z")
                status, summary = server.process(json.dumps(second).encode(), llm=False)
                self.assertEqual(status, HTTPStatus.OK, summary)
                self.assertTrue(all(rep["assessment"]["status"] == "calibration_reference" for rep in summary["reps"]))
                self.assertEqual(len(model.calls), 1)
                self.assertEqual(len(server.summaries), 2)
                self.assertTrue((base / "landing/user-1/before-reset.json").exists())
            finally:
                server.server_close()

    def test_http_options_health_and_feedback_lookup(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            config = FrontendConfig(str(base / "landing"), str(base / "silver"), str(base / "gold"))
            server = DemoServer(("127.0.0.1", 0), config, analysis=DemoAnalysis(model=FakeModel()))
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            thread.start()
            connection = HTTPConnection(*server.server_address, timeout=5)
            try:
                connection.request("GET", "/api/health")
                response = connection.getresponse()
                self.assertEqual(response.status, HTTPStatus.OK)
                self.assertEqual(json.loads(response.read())["form_analysis"]["status"], "ready")
                connection.request("GET", "/api/camera-logs?participant_id=user-1")
                response = connection.getresponse()
                self.assertEqual(response.status, HTTPStatus.OK)
                self.assertEqual(json.loads(response.read()), [])
                connection.request("GET", "/api/camera-logs?participant_id=..%2Fbad")
                response = connection.getresponse()
                self.assertEqual(response.status, HTTPStatus.BAD_REQUEST)
                response.read()
                connection.request("POST", "/api/replays?joint_flag_threshold=nan", b'{}')
                response = connection.getresponse()
                self.assertEqual(response.status, HTTPStatus.UNPROCESSABLE_ENTITY)
                response.read()
                connection.request("POST", "/api/replays", b'{"participant_id":"user-1","session_id":"missing"}')
                response = connection.getresponse()
                self.assertEqual(response.status, HTTPStatus.NOT_FOUND)
                response.read()
                for option in ("joint_flag_threshold=nan", "joint_flag_threshold=-1", "llm=invalid",
                               "arm_position=sideways"):
                    connection.request("POST", f"/api/sessions?{option}", b"{}", {"Content-Type": "application/json"})
                    response = connection.getresponse()
                    self.assertEqual(response.status, HTTPStatus.UNPROCESSABLE_ENTITY)
                    response.read()
                connection.request("POST", "/api/feedback", b'{"session_id":"missing"}')
                response = connection.getresponse()
                self.assertEqual(response.status, HTTPStatus.NOT_FOUND)
                response.read()
                connection.request("POST", "/api/feedback", b'{}')
                response = connection.getresponse()
                self.assertEqual(response.status, HTTPStatus.BAD_REQUEST)
                response.read()
                connection.request("POST", "/api/references/reset", b'{"participant_id":"../bad"}')
                response = connection.getresponse()
                self.assertEqual(response.status, HTTPStatus.BAD_REQUEST)
                response.read()
                connection.request("POST", "/api/references/reset", b'{"participant_id":"user-1"}')
                response = connection.getresponse()
                self.assertEqual(response.status, HTTPStatus.OK)
                self.assertEqual(json.loads(response.read())["reference_reps_used"], 0)
            finally:
                connection.close()
                server.shutdown()
                thread.join(timeout=2)
                server.server_close()

    def test_real_pipeline_upload_then_feedback_and_repeat_request(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            config = FrontendConfig(str(base / "landing"), str(base / "silver"), str(base / "gold"))
            generated = []
            def feedback(prediction):
                generated.append(prediction)
                return {"status": "generated", "summary": "Compared with your reference reps.", "feedback": []}
            model = FakeModel()
            analysis = DemoAnalysis(model=model, feedback_generator=feedback)
            server = DemoServer(("127.0.0.1", 0), config, analysis=analysis)
            try:
                payload = session_payload(5, fps=15)
                status, result = server.process(json.dumps(payload).encode())
                self.assertEqual(status, HTTPStatus.OK, result)
                self.assertEqual(len(generated), 0)  # Upload never waits on an LLM.
                self.assertTrue(model.calls)
                status, updated = server.feedback(json.dumps({"session_id": payload["session_id"]}).encode())
                self.assertEqual(status, HTTPStatus.OK)
                self.assertEqual(len(generated), len(model.calls))
                self.assertEqual(updated["reps"][-1]["assessment"]["llm_feedback"]["status"], "generated")
                server.feedback(json.dumps({"session_id": payload["session_id"]}).encode())
                self.assertEqual(len(generated), len(model.calls))
                self.assertEqual(server.feedback(b'{"session_id":"missing"}')[0], HTTPStatus.NOT_FOUND)
                self.assertEqual(server.feedback(b'{}')[0], HTTPStatus.BAD_REQUEST)
            finally:
                server.server_close()


if __name__ == "__main__":
    unittest.main()
