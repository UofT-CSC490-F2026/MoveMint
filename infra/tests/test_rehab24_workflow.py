"""Pinned REHAB24 S3 selection, accepted silver and verified exercise gold."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import pyarrow.parquet as pq

from data_pipeline.tests.test_rehab24 import decoder, fixture, mapper
from infra.scripts import workflow
from infra.tests.test_workflow import MemoryS3
from infra.worker import exercise_gold_worker, rehab24_worker, workflow_worker as worker
from infra.worker.run_requests import prepare_gold


class REHAB24WorkflowTests(unittest.TestCase):
    def test_s3_sources_through_accepted_silver_and_gold(self):
        s3 = MemoryS3()
        storage = SimpleNamespace(raw_bucket="raw", cleaned_bucket="cleaned")
        with tempfile.TemporaryDirectory() as directory:
            # Two people, so the labelled exercise gold can hold one out as test.
            root = fixture(Path(directory), people=(7, 8))
            prefix = "datasets/REHAB24/v1"
            for path in root.rglob("*"):
                if path.is_file() and path.name != "model.task":
                    s3.put_object("raw", prefix + "/" + path.relative_to(root).as_posix(), path.read_bytes())
            excluded = ["videos/Ex1/CPM_124-Camera18-30fps-transposed.mp4", "videos/Ex2/PM_002-Camera17-30fps.mp4", "Segmentation.txt"]
            for path in excluded:
                s3.put_object("raw", prefix + "/" + path, b"excluded")
            def pages(**options):
                return [{"Contents": [{"Key": key, "Size": len(versions[-1])}
                                       for (bucket, key), versions in s3.objects.items()
                                       if bucket == options["Bucket"] and key.startswith(options["Prefix"])]}]
            with patch.object(s3, "get_paginator", create=True, return_value=SimpleNamespace(paginate=pages)):
                request = workflow.prepare_from_s3(s3, storage, "rehab24", "rehab24-test", prefix)
            manifest = worker.load_request_manifest(s3, request, "raw")
            self.assertEqual(len(manifest["files"]), 5)
            self.assertTrue(all(e["path"] not in excluded for e in manifest["files"]))
            # Changing the current object must not affect the pinned run.
            s3.put_object("raw", prefix + "/Segmentation.csv", b"changed after preparation")
            local = root / "silver"
            original_build = rehab24_worker.build_silver
            original_verify = rehab24_worker.verify_silver
            attempt = str(uuid4())
            output = worker.attempt_location(request, attempt, "cleaned")
            def build(staged, inputs, _output):
                with patch("data_pipeline.rehab24.REHAB24Mapper", side_effect=mapper):
                    paths = original_build(staged, inputs, str(local))
                for name, path in paths.items():
                    s3.put_object(*worker.split_uri(worker.output_uri(output, "rehab24", name)), Path(path).read_bytes())
            with patch.object(rehab24_worker, "build_silver", side_effect=build):
                worker.process(s3, request, manifest, attempt, output)
            def verify(staged, inputs, _output):
                with patch("infra.worker.rehab24_worker.decode_video", side_effect=decoder):
                    return original_verify(staged, inputs, str(local))
            with patch.object(rehab24_worker, "verify_silver", side_effect=verify):
                worker.verify(s3, request, manifest, attempt, output)
            accepted = worker.record_success(s3, request, attempt, output)
            self.assertEqual(accepted["summary"]["correct_reps"], 4)
            self.assertEqual(accepted["summary"]["incorrect_reps"], 4)
            # Independent source checks reject a changed label, even with valid schemas.
            path = local / "rehab24/rep_annotations.parquet"
            original = pq.read_table(path)
            rows = original.to_pylist()
            rows[0]["correct"] = False
            import pyarrow as pa
            pq.write_table(pa.Table.from_pylist(rows, schema=original.schema), path)
            with worker.staged_sources(s3, manifest) as staged:
                with self.assertRaisesRegex(ValueError, "labels/boundaries"), \
                     patch("infra.worker.rehab24_worker.decode_video", side_effect=decoder):
                    original_verify(staged, manifest, str(local))
            gold_request = prepare_gold(s3, storage, "exercise-gold-rehab24-test", ["rehab24-test"], dataset="exercise_gold")
            gold_manifest = exercise_gold_worker.load_manifest(s3, gold_request, "raw", "cleaned")
            gold_attempt = str(uuid4())
            gold_output = worker.attempt_location(gold_request, gold_attempt, "cleaned")
            exercise_gold_worker.process(s3, gold_request, gold_manifest, gold_attempt, gold_output)
            exercise_gold_worker.verify(s3, gold_request, gold_manifest, gold_attempt, gold_output)
            gold = worker.record_success(s3, gold_request, gold_attempt, gold_output)
            self.assertEqual(gold["summary"]["exercise_windows"], {"shoulder_abduction": 4, "side_leg_raise": 4})
            self.assertEqual(gold["summary"]["labelled_windows"], 8)


if __name__ == "__main__":
    unittest.main()
