"""Bounded concurrency, progressive delivery, transport reuse and cache parity."""

from copy import deepcopy
from http.client import HTTPConnection
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from threading import Condition, Event, Thread
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pyarrow.parquet as pq

from form_analysis.demo_integration import DemoAnalysis
from form_analysis.feedback_config import FeedbackConfig
from form_analysis.feedback_runtime import FeedbackRuntime
from data_pipeline.demo.processing_cache import SessionProcessingCache
from data_pipeline.demo.server import DemoServer
from data_pipeline.frontend import land_payload, run_gold, run_silver
from data_pipeline.shared.config import FrontendConfig
from data_pipeline.tests.frontend_fixtures import session_payload
from test_demo_integration import FakeModel


def pending(session, markers):
    return {"session_id": session, "reps": [
        {"rep_index": index, "assessment": {"marker": marker, "status": "assessed",
          "predicted_correct": False, "llm_feedback": {"status": "pending"}}}
        for index, marker in enumerate(markers)
    ]}


class FeedbackConcurrencyTests(unittest.TestCase):
    def test_http_stream_delivers_fast_rep_before_slow_rep_and_duplicates_share_job(self):
        release, slow_started = Event(), Event()
        calls = []

        def generate(prediction):
            marker = prediction["marker"]
            calls.append(marker)
            if marker == "slow":
                slow_started.set()
                if not release.wait(5):
                    raise RuntimeError("test worker was not released")
            return {"status": "generated", "summary": marker}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = FrontendConfig(str(root / "landing"), str(root / "silver"), str(root / "gold"))
            analysis = DemoAnalysis(model=FakeModel(), feedback_generator=generate)
            server = DemoServer(("127.0.0.1", 0), config, analysis=analysis)
            server.summaries.extend([pending("first", ["slow", "fast"]), pending("second", ["other"])])
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
            thread.start()
            connection = HTTPConnection(*server.server_address, timeout=4)
            try:
                connection.request("POST", "/api/feedback?stream=true", b'{"session_id":"first"}')
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn("application/x-ndjson", response.getheader("Content-Type"))
                self.assertEqual(json.loads(response.readline())["type"], "snapshot")
                event = json.loads(response.readline())
                self.assertEqual(event["type"], "rep_feedback")
                self.assertEqual(event["rep_index"], 1)
                self.assertEqual(event["feedback"]["summary"], "fast")
                self.assertTrue(slow_started.wait(2))
                first_job = server.feedback_jobs["first"]
                self.assertIs(server.start_feedback(b'{"session_id":"first"}')[1], first_job)
                # The global feedback lock must not make this independent session wait.
                _, second = server.start_feedback(b'{"session_id":"second"}')
                with second.condition:
                    self.assertTrue(second.condition.wait_for(lambda: second.done, timeout=2))
                self.assertFalse(first_job.done)
                release.set()
                events = [json.loads(line) for line in response.readlines()]
                self.assertEqual(events[-1]["type"], "complete")
                result = server.feedback(b'{"session_id":"first"}')[1]
                self.assertEqual([r["assessment"]["llm_feedback"]["summary"] for r in result["reps"]], ["slow", "fast"])
                self.assertEqual(sorted(calls), ["fast", "other", "slow"])
                self.assertIn("feedback_first_result", result["timings_s"])
                self.assertIn("queue_s", result["reps"][0]["assessment"]["llm_feedback"]["telemetry"])
                saved = json.loads((root / "debug/first.json").read_text())
                self.assertEqual(saved, result)
            finally:
                release.set()
                connection.close()
                server.shutdown()
                thread.join(2)
                server.server_close()

    def test_workers_are_bounded_and_failure_does_not_discard_other_reps(self):
        runtime = FeedbackRuntime(workers=3)
        release = Event()
        condition = Condition()
        active = maximum = entered = 0

        def generate(prediction):
            nonlocal active, maximum, entered
            with condition:
                active += 1
                maximum = max(maximum, active)
                entered += 1
                condition.notify_all()
            try:
                if not release.wait(5):
                    raise RuntimeError("test worker was not released")
                if prediction["marker"] == 2:
                    raise RuntimeError("private error text")
                return {"status": "generated", "summary": str(prediction["marker"])}
            finally:
                with condition:
                    active -= 1

        analysis = DemoAnalysis(model=FakeModel(), feedback_generator=generate, feedback_runtime=runtime)
        summary = pending("bounded", list(range(6)))
        thread = Thread(target=analysis.complete_feedback, args=(summary,))
        thread.start()
        try:
            with condition:
                self.assertTrue(condition.wait_for(lambda: entered >= 3, timeout=2))
                self.assertEqual(active, 3)
            release.set()
            thread.join(3)
            self.assertFalse(thread.is_alive())
            self.assertLessEqual(maximum, 3)
            results = [r["assessment"]["llm_feedback"] for r in summary["reps"]]
            self.assertEqual([r["status"] for r in results].count("generated"), 5)
            self.assertEqual(results[2]["status"], "error")
            self.assertNotIn("private error text", json.dumps(results))
            analysis.complete_feedback(summary)
            self.assertEqual(entered, 6)  # Retry reads do not regenerate completed/error reps.
        finally:
            release.set()
            thread.join(3)
            runtime.close()

    @unittest.skipUnless(importlib.util.find_spec("openai"), "Install requirements-llm.txt")
    def test_client_reused_and_transport_retries_measured_separately(self):
        import httpx2 as httpx
        from test_llm_feedback import completion, prediction

        calls = []
        def handler(request):
            calls.append(request)
            if len(calls) == 1:
                return httpx.Response(500, json={"error": {"message": "temporary test error"}})
            if len(calls) == 4:
                generic = json.dumps({"summary": "Hold onto something.", "finding_ids": ["finding_1"]})
                return httpx.Response(200, json=completion(text=generic))
            return httpx.Response(200, json=completion())

        def http_client(**options):
            return httpx.Client(transport=httpx.MockTransport(handler), **options)

        runtime = FeedbackRuntime()
        config = FeedbackConfig(api_key="test-no-network")
        try:
            with patch("openai.DefaultHttpxClient", side_effect=http_client) as make, \
                    patch("form_analysis.feedback_config.FeedbackConfig.load", return_value=config):
                first = runtime.submit(runtime.generate, prediction()).result(timeout=5)
                second = runtime.submit(runtime.generate, prediction()).result(timeout=5)
                third = runtime.submit(runtime.generate, prediction()).result(timeout=5)
                self.assertEqual(make.call_count, 1)
            self.assertEqual(len(calls), 5)
            self.assertEqual(first["telemetry"]["http_attempts"], 2)
            self.assertEqual(first["telemetry"]["transport_retries"], 1)
            self.assertEqual(first["telemetry"]["grounding_retries"], 0)
            self.assertEqual(second["telemetry"]["http_attempts"], 1)
            self.assertEqual(third["telemetry"]["grounding_retries"], 1)
            self.assertEqual(third["telemetry"]["transport_retries"], 0)
            self.assertEqual(third["telemetry"]["api_calls"], 2)
            client = runtime.client(config)
            self.assertFalse(client.is_closed())
        finally:
            runtime.close()
        self.assertTrue(client.is_closed())


class ProcessingCacheTests(unittest.TestCase):
    def test_matches_full_pipeline_and_only_new_or_changed_recordings_are_processed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payloads = [session_payload(3, fps=10, session_id="later", captured_at="2026-10-24T14:00:00Z"),
                        session_payload(2, fps=10, session_id="earlier", captured_at="2026-10-23T14:00:00Z")]
            paths = [land_payload(json.dumps(payload), str(root / "landing")) for payload in payloads]
            silver, _ = run_silver(paths, str(root / "uncached-silver"))
            expected = run_gold(silver, str(root / "uncached-gold"))
            cache = SessionProcessingCache(root / "cache", root / "gold")
            with patch("data_pipeline.session_cache.run_silver", wraps=run_silver) as clean:
                cache.process(paths[:1], paths[0])
                _, actual, sources, _, counts = cache.process(paths, paths[1])
                self.assertEqual((counts["hits"], counts["misses"]), (1, 1))
                self.assertEqual(clean.call_count, 2)
                self.assertTrue(all(len(call.args[0]) == 1 for call in clean.call_args_list))
                # Every table the full pipeline writes, such as arm_positions, must survive caching.
                self.assertEqual(set(actual), set(expected))
                for name in actual:
                    def records(path):
                        rows = pq.read_table(path).to_pylist()
                        for row in rows:
                            row.pop("gold_run_id", None)
                        return sorted(rows, key=lambda row: (row.get("recording_id", row.get("participant_id")), row.get("rep_index", 0)))
                    self.assertEqual(records(actual[name]), records(expected[name]), name)
                # Persistent cache survives a server restart; selection still uses active history.
                restored = SessionProcessingCache(root / "cache", root / "gold")
                _, _, _, _, warm = restored.process(paths, paths[1])
                self.assertEqual((warm["hits"], warm["misses"]), (2, 0))
                self.assertEqual(clean.call_count, 2)
                _, reset_gold, reset_sources, _, reset = restored.process(paths[1:], paths[1])
                self.assertEqual(len(reset_sources), 1)
                self.assertEqual(len(sources), 2)
                self.assertEqual(pq.read_table(reset_gold["session_rep_features"]).num_rows, 2)
                self.assertEqual(reset["misses"], 0)
                # A changed source file must not reuse measurements from its old contents.
                changed = deepcopy(payloads[0])
                changed["captured_at"] = "2026-10-25T14:00:00Z"
                Path(paths[0]).write_text(json.dumps(changed), encoding="utf-8")
                _, _, _, _, invalidated = restored.process(paths, paths[1])
                self.assertEqual((invalidated["hits"], invalidated["misses"]), (1, 1))
                self.assertEqual(clean.call_count, 3)
                newer = SessionProcessingCache(root / "cache", root / "gold", version="future-pipeline")
                _, _, _, _, new_version = newer.process(paths[1:], paths[1])
                self.assertEqual(new_version["misses"], 1)
                self.assertEqual(clean.call_count, 4)


if __name__ == "__main__":
    unittest.main()
