"""Archive safety and pinned bronze -> silver -> gold contracts, without AWS."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from uuid import uuid4
from unittest.mock import patch
import zipfile

from a2.infra.tests.test_workflow import MemoryS3
from a2.infra.worker import exercise_gold_worker, workflow_worker as worker
from a2.infra.worker.exercise_worker import extract_archive
from a2.infra.worker.run_requests import prepare, prepare_gold
from a2.pipelines.shared.exercise_sources import EXERCISE_SOURCES
from a2.pipelines.tests.test_kinecal import write_kinecal


class ExerciseWorkflowTests(unittest.TestCase):
    def test_archive_traversal_and_duplicate_paths_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "source.zip"
            for names in (("../escape.txt",), ("x.txt", "x.txt")):
                with zipfile.ZipFile(archive, "w") as z:
                    for name in names:
                        z.writestr(name, b"data")
                with self.assertRaises(ValueError):
                    extract_archive(archive, Path(tmp) / "out")

    def test_selected_balance_runs_from_pinned_archive_through_verified_gold(self):
        storage = SimpleNamespace(raw_bucket="raw", cleaned_bucket="cleaned")
        s3 = MemoryS3()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_kinecal(root, {"40": "NF"})
            source = root / "kinecal/40/40_STS-5"
            exercise = "single_leg_balance"
            movement = EXERCISE_SOURCES[exercise]["movement"]
            archive = root / "source.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.write(root / "register.csv", "register.csv")
                z.writestr("inventory.json", b"{}")
                for f in (source / "skel").iterdir():
                    z.write(f, f"kinecal/40/40_{movement}/skel/{f.name}")
            provenance = root / "source.json"
            provenance.write_text(json.dumps({"exercise_id": exercise, **EXERCISE_SOURCES[exercise]}))
            request = prepare(s3, storage, exercise, "balance-test", {"source.zip": archive, "source.json": provenance})
            manifest = worker.load_request_manifest(s3, request, "raw")
            attempt = str(uuid4())
            output = worker.attempt_location(request, attempt, "cleaned")
            # Arrow S3 writes are redirected to local scratch; plain boto3 receipts stay in MemoryS3.
            from a2.infra.worker import exercise_worker
            local = root / "silver"
            original_build, original_verify = exercise_worker.build_silver, exercise_worker.verify_silver
            with patch.object(exercise_worker, "build_silver") as cloud_build:
                def build(staged, name, _out):
                    paths = original_build(staged, name, str(local))
                    for key, path in paths.items():
                        uri = worker.output_uri(output, exercise, key)
                        bucket, object_key = worker.split_uri(uri)
                        s3.put_object(bucket, object_key, Path(path).read_bytes())
                    return paths
                cloud_build.side_effect = build
                worker.process(s3, request, manifest, attempt, output)
            with patch.object(exercise_worker, "verify_silver", side_effect=lambda staged, name, _out: original_verify(staged, name, str(local))):
                worker.verify(s3, request, manifest, attempt, output)
            accepted = worker.record_success(s3, request, attempt, output)
            self.assertEqual(accepted["summary"]["rows"]["rep_annotations"], 0)
            gold_request = prepare_gold(s3, storage, "exercise-gold-test", ["balance-test"], dataset="exercise_gold")
            gold_manifest = exercise_gold_worker.load_manifest(s3, gold_request, "raw", "cleaned")
            gold_attempt = str(uuid4())
            gold_output = worker.attempt_location(gold_request, gold_attempt, "cleaned")
            exercise_gold_worker.process(s3, gold_request, gold_manifest, gold_attempt, gold_output)
            exercise_gold_worker.verify(s3, gold_request, gold_manifest, gold_attempt, gold_output)
            result = worker.record_success(s3, gold_request, gold_attempt, gold_output)
            self.assertEqual(result["summary"]["exercise_windows"], {exercise: 1})
            self.assertEqual(result["summary"]["labelled_windows"], 0)


if __name__ == "__main__":
    unittest.main()
