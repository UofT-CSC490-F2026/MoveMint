"""Frontend session workflow contracts on synthetic sessions; all S3 interactions stay in memory."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from uuid import uuid4

from a2.infra.scripts import workflow
from a2.infra.tests.test_workflow import MemoryS3
from a2.infra.worker import frontend_worker as frontend, workflow_worker as worker
from a2.pipelines.tests.frontend_fixtures import session_payload


STORAGE = SimpleNamespace(raw_bucket="raw", cleaned_bucket="cleaned")


class FrontendWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.s3 = MemoryS3()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def landing(self, name, sessions):
        """Write (participant_id, session_id, captured_at) sessions as landed JSON files."""
        base = self.root / name
        for participant, session, captured in sessions:
            path = base / participant / f"{session}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = session_payload(3, session_id=session, participant_id=participant, captured_at=captured)
            path.write_text(json.dumps(payload), encoding="utf-8")
        return base

    def run_frontend(self, run_id, landing, previous=None):
        previous_ref = workflow.accepted_reference(self.s3, STORAGE, previous, "frontend")
        request = workflow.prepare(self.s3, STORAGE, "frontend", run_id, workflow.prepare_frontend_inputs(landing),
                                   {"previous_frontend": previous_ref})
        manifest = frontend.load_manifest(self.s3, request, "raw", "cleaned")
        attempt = str(uuid4())
        output = worker.attempt_location(request, attempt, "cleaned")
        frontend.process(self.s3, request, manifest, attempt, output)
        frontend.verify(self.s3, request, manifest, attempt, output)
        return worker.record_success(self.s3, request, attempt, output)

    def test_sessions_become_verified_silver_and_session_gold(self):
        landing = self.landing("first", [("user-1", "sess-a", "2026-10-23T14:00:00Z"),
                                         ("user-2", "sess-b", "2026-10-23T15:00:00Z")])
        record = self.run_frontend("frontend-001", landing)
        self.assertEqual(set(record["outputs"]), set(worker.OUTPUT_FILES["frontend"][1]))
        self.assertTrue(all("/frontend/" in entry["uri"] for entry in record["outputs"].values()))
        summary = record["summary"]
        self.assertEqual((summary["sessions"], summary["participants"]), (2, 2))
        self.assertGreater(summary["reps"], 0)
        self.assertEqual(summary["carried_forward_baselines"], 0)

    def test_previous_run_keeps_complete_baselines(self):
        first = self.run_frontend("frontend-001", self.landing("first", [("user-1", "sess-a", "2026-10-23T14:00:00Z")]))
        later = self.landing("later", [("user-1", "sess-c", "2026-10-24T14:00:00Z")])
        second = self.run_frontend("frontend-002", later, previous="frontend-001")
        self.assertEqual(second["summary"]["carried_forward_baselines"], first["summary"]["rows"]["rep_baselines"])

    def test_misplaced_or_invalid_sessions_never_upload(self):
        landing = self.landing("bad", [("user-1", "sess-a", "2026-10-23T14:00:00Z")])
        (landing / "user-1" / "sess-a.json").rename(landing / "user-1" / "renamed.json")
        with self.assertRaisesRegex(ValueError, "expected user-1/sess-a.json"):
            workflow.prepare_frontend_inputs(landing)
        (landing / "user-1" / "renamed.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            workflow.prepare_frontend_inputs(landing)
        self.assertEqual(self.s3.objects, {})

    def test_manifest_requires_an_explicit_baseline_choice(self):
        landing = self.landing("first", [("user-1", "sess-a", "2026-10-23T14:00:00Z")])
        request = workflow.prepare(self.s3, STORAGE, "frontend", "frontend-001", workflow.prepare_frontend_inputs(landing))
        with self.assertRaisesRegex(ValueError, "previous_frontend"):
            frontend.load_manifest(self.s3, request, "raw", "cleaned")
