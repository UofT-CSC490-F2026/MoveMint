"""Manifest and accepted-output contracts; all S3 interactions stay in memory."""

import base64
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from botocore.exceptions import ClientError
from botocore.response import StreamingBody

from a2.infra.scripts import workflow
from a2.infra.worker import workflow_worker as worker


class MemoryS3:
    exceptions = SimpleNamespace(ClientError=ClientError)

    def __init__(self):
        self.objects = {}
        self.checksums = {}  # (bucket, key) -> ChecksumSHA256 per version, as S3 stores them
        self.calls = []

    def put_object(self, Bucket, Key, Body, **options):
        self.calls.append((Bucket, Key, options))
        versions = self.objects.setdefault((Bucket, Key), [])
        if versions and options.get("IfNoneMatch") == "*":
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
        content = Body.read() if hasattr(Body, "read") else Body
        versions.append(content)
        self.checksums.setdefault((Bucket, Key), []).append(options.get("ChecksumSHA256"))
        return {"VersionId": str(len(versions))}

    def copy_object(self, Bucket, Key, CopySource, ChecksumAlgorithm=None):
        content = self.get_object(CopySource["Bucket"], CopySource["Key"], CopySource.get("VersionId"))["Body"].read()
        checksum = base64.b64encode(hashlib.sha256(content).digest()).decode() if ChecksumAlgorithm == "SHA256" else None
        return self.put_object(Bucket, Key, content, **({"ChecksumSHA256": checksum} if checksum else {}))

    def head_object(self, Bucket, Key, ChecksumMode=None):
        if not self.objects.get((Bucket, Key)):
            raise ClientError({"Error": {"Code": "404"}}, "HeadObject")
        versions = self.objects[(Bucket, Key)]
        head = {"VersionId": str(len(versions)), "ContentLength": len(versions[-1])}
        checksum = self.checksums[(Bucket, Key)][-1]
        if ChecksumMode == "ENABLED" and checksum:
            head.update(ChecksumSHA256=checksum, ChecksumType="FULL_OBJECT")
        return head

    def get_object(self, Bucket, Key, VersionId=None):
        versions = self.objects[(Bucket, Key)]
        version = int(VersionId) if VersionId else len(versions)
        content = versions[version - 1]
        return {"Body": StreamingBody(io.BytesIO(content), len(content)), "VersionId": str(version), "ContentLength": len(content)}


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.s3 = MemoryS3()
        self.request = dict(run_id="test-run", dataset="clinical", manifest_uri="s3://raw/uploads/test-run/request.json",
                            manifest_version="1", manifest_sha256="0" * 64)
        self.attempt = str(uuid4())
        self.output = worker.attempt_location(self.request, self.attempt, "cleaned")

    def manifest(self, paths=None):
        paths = paths or {"Kinect/Positions/m05_s01_e01.txt": b"positions"}
        files = []
        for path, data in paths.items():
            self.s3.put_object(Bucket="raw", Key="uploads/test-run/sources/" + path, Body=data)
            files.append(dict(path=path, size=len(data), version_id="1", sha256=hashlib.sha256(data).hexdigest()))
        manifest = dict(schema_version=1, run_id="test-run", dataset="clinical",
                        raw_uri="s3://raw/uploads/test-run/sources", files=files)
        self.save_manifest(manifest)
        return manifest

    def save_manifest(self, manifest):
        content = worker.json_bytes(manifest)
        response = self.s3.put_object(Bucket="raw", Key="uploads/test-run/request.json", Body=content)
        self.request.update(manifest_version=response["VersionId"], manifest_sha256=hashlib.sha256(content).hexdigest())

    def report(self, attempt=None):
        attempt = attempt or self.attempt
        output = worker.attempt_location(self.request, attempt, "cleaned")
        outputs = {}
        for name in ("recordings", "pose_frames", "rep_annotations"):
            uri = f"{output}/ui_prmd/{name}.parquet"
            bucket, key = worker.split_uri(uri)
            self.s3.put_object(Bucket=bucket, Key=key, Body=b"test output")
            outputs[name] = worker.object_info(self.s3, uri)
        return dict(request=deepcopy(self.request), attempt_id=attempt, outputs=outputs,
                    verified=True, summary={"rows": {}}, image="pinned-image")

    def save_report(self, report, filename="verified.json"):
        output = worker.attempt_location(self.request, report["attempt_id"], "cleaned")
        bucket, prefix = worker.split_uri(output)
        worker.put_json(self.s3, bucket, prefix + "/" + filename, report)
        return output

    def test_prepare_uploads_manifest_last_and_pins_every_source(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.txt"
            path.write_bytes(b"source")
            request = workflow.prepare(self.s3, SimpleNamespace(raw_bucket="raw"), "clinical", "test-run", {"input.txt": path})
        self.assertEqual(self.s3.calls[-1][1], "uploads/test-run/request.json")
        manifest = worker.load_request_manifest(self.s3, request, "raw")
        self.assertEqual(manifest["files"][0]["version_id"], "1")
        self.assertEqual(manifest["files"][0]["sha256"], hashlib.sha256(b"source").hexdigest())
        self.assertTrue(all(call[2]["IfNoneMatch"] == "*" for call in self.s3.calls))

    def test_s3_batch_requires_a_pair_and_pins_the_published_versions(self):
        prefix = "datasets/ui_prmd/reviewed"
        position = "Kinect/Positions/m05_s01_e01_positions.txt"
        angle = "Kinect/Angles/m05_s01_e01_angles.txt"
        storage = SimpleNamespace(raw_bucket="raw")
        self.s3.put_object(Bucket="raw", Key=f"{prefix}/{position}", Body=b"positions")

        def pages(**options):
            self.assertEqual(options, {"Bucket": "raw", "Prefix": prefix + "/"})
            yield {"Contents": [{"Key": key, "Size": len(versions[-1])}
                                for (bucket, key), versions in self.s3.objects.items()
                                if bucket == "raw" and key.startswith(prefix + "/")]}

        with patch.object(self.s3, "get_paginator", create=True, return_value=SimpleNamespace(paginate=pages)):
            with self.assertRaisesRegex(ValueError, "matching"):
                workflow.prepare_from_s3(self.s3, storage, "clinical", "test-run", prefix)
            self.assertNotIn(("raw", "uploads/test-run/request.json"), self.s3.objects)
            self.s3.put_object(Bucket="raw", Key=f"{prefix}/{angle}", Body=b"angles")
            request = workflow.prepare_from_s3(self.s3, storage, "clinical", "test-run", prefix)

        self.s3.put_object(Bucket="raw", Key=f"{prefix}/{position}", Body=b"updated")
        manifest = worker.load_request_manifest(self.s3, request, "raw")
        self.assertEqual(manifest["raw_uri"], f"s3://raw/{prefix}")
        with worker.staged_sources(self.s3, manifest) as root:
            self.assertEqual((root / position).read_bytes(), b"positions")
            self.assertEqual((root / angle).read_bytes(), b"angles")

    def test_s3_batch_pairs_incorrect_reps_too(self):
        """UI-PRMD names incorrect reps *_positions_inc.txt / *_angles_inc.txt."""
        prefix = "datasets/ui_prmd/v1"
        storage = SimpleNamespace(raw_bucket="raw")
        for name in ("Positions/m05_s01_e01_positions.txt", "Angles/m05_s01_e01_angles.txt",
                     "Positions/m05_s01_e01_positions_inc.txt"):
            self.s3.put_object(Bucket="raw", Key=f"{prefix}/Kinect/{name}", Body=name.encode())

        def pages(**options):
            yield {"Contents": [{"Key": key, "Size": len(versions[-1])}
                                for (bucket, key), versions in self.s3.objects.items() if key.startswith(prefix + "/")]}

        with patch.object(self.s3, "get_paginator", create=True, return_value=SimpleNamespace(paginate=pages)):
            with self.assertRaisesRegex(ValueError, "matching"):  # the incorrect rep's angles are missing
                workflow.prepare_from_s3(self.s3, storage, "clinical", "inc-run", prefix)
            self.s3.put_object(Bucket="raw", Key=f"{prefix}/Kinect/Angles/m05_s01_e01_angles_inc.txt", Body=b"a")
            request = workflow.prepare_from_s3(self.s3, storage, "clinical", "inc-run", prefix)
        self.assertEqual(len(worker.load_request_manifest(self.s3, request, "raw")["files"]), 4)

    def test_kinecal_prepare_uploads_only_inventory_and_register(self):
        for dataset, groups in worker.KINECAL_GROUPS.items():
            with self.subTest(dataset=dataset), \
                 patch("a2.pipelines.kinecal._get", return_value=b"register") as get, \
                 patch("a2.pipelines.kinecal.build_inventory", return_value={"groups": list(groups)}) as build:
                storage = SimpleNamespace(raw_bucket="raw")
                request = workflow.prepare_kinecal(self.s3, storage, dataset, dataset)
                manifest = worker.load_request_manifest(self.s3, request, "raw")
                self.assertEqual({entry["path"] for entry in manifest["files"]}, {"register.csv", "inventory.json"})
                get.assert_called_once_with("kinecal/1.0.3/register.csv")
                build.assert_called_once_with("register", groups)

    def test_kinecal_worker_checks_inventory_and_preserves_label_provenance(self):
        from a2.infra.worker import kinecal_worker
        from a2.pipelines import kinecal
        from a2.pipelines.tests.test_kinecal import write_kinecal

        def info(data):
            return {"size": len(data), "etag": hashlib.md5(data, usedforsecurity=False).hexdigest()}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, staged, output = root / "source", root / "staged", root / "silver"
            write_kinecal(source, {"2": "HA", "300": "FHs"})
            staged.mkdir()
            register = (source / "register.csv").read_bytes()
            (staged / "register.csv").write_bytes(register)
            frames = {path.relative_to(source).as_posix(): path.read_bytes()
                      for path in sorted((source / "kinecal" / "2").rglob("*.txt"))}
            inventory = {"schema_version": 1, "release": kinecal.VERSION_PREFIX, "movement": "STS-5",
                         "groups": ["HA", "NF"], "register": info(register),
                         "objects": [{"key": key, **info(data)} for key, data in frames.items()]}
            (staged / "inventory.json").write_bytes(worker.json_bytes(inventory))
            with patch.object(kinecal, "_get", side_effect=lambda key: frames[key.removeprefix(kinecal.VERSION_PREFIX)]):
                with self.assertRaisesRegex(ValueError, "cohort"):
                    kinecal_worker.build_silver(staged, "kinecal_fallers", str(output))
                kinecal_worker.build_silver(staged, "kinecal", str(output))
                with patch.object(kinecal_worker, "build_inventory", return_value=inventory):
                    summary = kinecal_worker.verify_silver(staged, "kinecal", str(output))
                with patch.object(kinecal_worker, "build_inventory", return_value={**inventory, "objects": []}):
                    with self.assertRaisesRegex(ValueError, "complete"):
                        kinecal_worker.verify_silver(staged, "kinecal", str(output))
            self.assertEqual(summary["participants"], 1)
            self.assertEqual(summary["source_frames_verified"], len(frames))
            reps = kinecal_worker.read_tables(str(output), "kinecal")["rep_annotations"]
            self.assertEqual(set(reps["label_source"].to_pylist()), {"assumed_normal"})

    def test_partial_upload_and_empty_or_unsafe_inputs_never_commit_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "input.txt"
            path.write_bytes(b"source")
            for files in ({}, {"../input.txt": path}, {"ok.txt": path, "missing.txt": path / "missing"}):
                with self.subTest(files=files), self.assertRaises((ValueError, OSError)):
                    workflow.prepare(self.s3, SimpleNamespace(raw_bucket="raw"), "clinical", "test-run", files)
                self.assertNotIn(("raw", "uploads/test-run/request.json"), self.s3.objects)

    def test_manifest_version_and_hash_are_checked_before_processing(self):
        self.manifest()
        original = deepcopy(self.request)
        self.s3.put_object(Bucket="raw", Key="uploads/test-run/request.json", Body=b"new, invalid contents")
        self.assertEqual(worker.load_request_manifest(self.s3, original, "raw")["run_id"], "test-run")
        for changed in (dict(manifest_sha256="f" * 64), dict(manifest_uri="s3://other/uploads/test-run/request.json"),
                        dict(manifest_version="null"), dict(run_id="../other")):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                worker.load_request_manifest(self.s3, {**original, **changed}, "raw")

    def test_manifest_rejects_unsafe_duplicate_or_unversioned_sources(self):
        original = self.manifest()
        for path in ("../escape", "/absolute", "C:/escape", "a\\b", "a//b", "a/./b", ".", ""):
            manifest = deepcopy(original)
            manifest["files"][0]["path"] = path
            self.save_manifest(manifest)
            with self.subTest(path=path), self.assertRaises(ValueError):
                worker.load_request_manifest(self.s3, self.request, "raw")
        for change in (lambda m: m["files"].append(m["files"][0]),
                       lambda m: m["files"][0].update(version_id="null"),
                       lambda m: m["files"][0].update(size=True)):
            manifest = deepcopy(original)
            change(manifest)
            self.save_manifest(manifest)
            with self.assertRaises(ValueError):
                worker.load_request_manifest(self.s3, self.request, "raw")

    def test_source_staging_uses_pinned_versions_and_removes_temporary_files(self):
        manifest = self.manifest()
        self.s3.put_object(Bucket="raw", Key="uploads/test-run/sources/" + manifest["files"][0]["path"], Body=b"changed")
        with worker.staged_sources(self.s3, manifest) as root:
            self.assertEqual((root / manifest["files"][0]["path"]).read_bytes(), b"positions")
        self.assertFalse(root.exists())
        manifest["files"][0]["sha256"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "checksum/size"):
            with worker.staged_sources(self.s3, manifest):
                self.fail("Corrupt source must not be processed")

    def test_verification_failure_does_not_write_verified_or_success_record(self):
        manifest = self.manifest()
        report = self.report()
        self.save_report(report, "processed.json")
        with patch.object(worker, "verify_clinical", side_effect=ValueError("invalid canonical tables")):
            with self.assertRaisesRegex(ValueError, "canonical"):
                worker.verify(self.s3, self.request, manifest, self.attempt, self.output)
        self.assertFalse(any(key.endswith(("verified.json", "SUCCESS.json")) for bucket, key in self.s3.objects))

    def test_changed_processed_outputs_are_rejected_before_verification(self):
        report = self.report()
        self.save_report(report, "processed.json")
        bucket, key = worker.split_uri(report["outputs"]["pose_frames"]["uri"])
        self.s3.put_object(Bucket=bucket, Key=key, Body=b"tampered")
        with patch.object(worker, "verify_clinical") as verify:
            with self.assertRaisesRegex(ValueError, "changed"):
                worker.verify(self.s3, self.request, {}, self.attempt, self.output)
            verify.assert_not_called()

    def test_publication_requires_verified_complete_outputs_bound_to_attempt(self):
        original = self.report()
        for change in (lambda r: r.update(verified=False), lambda r: r["outputs"].pop("pose_frames"),
                       lambda r: r["outputs"]["recordings"].update(uri="s3://cleaned/another-attempt"),
                       lambda r: r.update(attempt_id=str(uuid4()))):
            self.s3.objects.pop(worker.split_uri(self.output + "/verified.json"), None)
            report = deepcopy(original)
            change(report)
            bucket, key = worker.split_uri(self.output + "/verified.json")
            worker.put_json(self.s3, bucket, key, report)
            with self.assertRaises(ValueError):
                worker.record_success(self.s3, self.request, self.attempt, self.output)
            self.assertNotIn(("cleaned", "runs/test-run/SUCCESS.json"), self.s3.objects)

    def test_duplicate_publication_retains_first_verified_attempt(self):
        self.save_report(self.report())
        first = worker.record_success(self.s3, self.request, self.attempt, self.output)
        second_id = str(uuid4())
        second_output = self.save_report(self.report(second_id))
        duplicate = worker.record_success(self.s3, self.request, second_id, second_output)
        self.assertEqual(duplicate, first)
        self.assertEqual(first["accepted_attempt"], self.attempt)
        self.assertEqual(len(self.s3.objects[("cleaned", "runs/test-run/SUCCESS.json")]), 1)
        self.request["manifest_sha256"] = "f" * 64
        third_id = str(uuid4())
        third_output = self.save_report(self.report(third_id))
        with self.assertRaisesRegex(ValueError, "different request"):
            worker.record_success(self.s3, self.request, third_id, third_output)

    def test_manual_launch_passes_only_complete_request_and_returns_execution_arn(self):
        from unittest.mock import Mock
        client = Mock()
        client.start_execution.return_value = {"executionArn": "execution"}
        self.assertEqual(workflow.start(client, {"state_machine_arn": "workflow"}, self.request), "execution")
        call = client.start_execution.call_args.kwargs
        self.assertEqual(json.loads(call["input"]), self.request)
        self.assertTrue(call["name"].startswith("test-run-"))

    def test_retry_contract_and_network_configuration_cover_all_stages(self):
        path = Path(__file__).parents[1] / "modules/workflow/workflow.asl.json.tftpl"
        template = (path.read_text().replace("${subnet_ids}", '["subnet-a","subnet-b"]')
                    .replace("${dataset_rule}", '{"Variable": "$.dataset", "StringEquals": "clinical"}'))
        for placeholder, seconds in (("execution", 7200), ("timeouts.process", 1200), ("timeouts.verify", 1200), ("timeouts.record", 600)):
            template = template.replace("${" + placeholder + "}", str(seconds))
        states = json.loads(template)["States"]
        self.assertEqual(states["FreshAttempt"]["Parameters"]["id.$"], "States.UUID()")
        self.assertEqual(states["RetryAttempt"]["Choices"][0]["NumericLessThan"], 2)
        self.assertEqual(states["RetryAttempt"]["Default"], "Failed")
        for phase, next_phase in (("Process", "Verify"), ("Verify", "Record"), ("Record", "Finish")):
            task = states[phase]
            self.assertEqual(task["Catch"][0]["Next"], "RetryAttempt")
            self.assertNotIn("Retry", task)  # A task retry would reuse a partially written prefix.
            self.assertEqual(task["Parameters"]["NetworkConfiguration"]["AwsvpcConfiguration"]["Subnets"], ["subnet-a", "subnet-b"])
            check = states["Check" + phase]
            self.assertEqual(check["Choices"][0]["Next"], next_phase)
            rejected = check["Choices"][1]
            self.assertEqual(rejected["Next"], "Rejected")
            self.assertEqual(rejected["And"][0], {"Variable": "$.task.Containers[0].ExitCode", "IsPresent": True})
            self.assertEqual(rejected["And"][1]["NumericEquals"], worker.INVALID_INPUT_EXIT)
            self.assertEqual(check["Default"], "RetryAttempt")
        self.assertEqual(states["Rejected"]["Type"], "Fail")

    def run_main(self, error):
        argv = ["process", "--run-id", "test-run", "--dataset", "clinical", "--manifest-uri", self.request["manifest_uri"],
                "--manifest-version", "1", "--manifest-sha256", "0" * 64, "--attempt-id", self.attempt]
        with patch.object(worker, "aws_client", return_value=self.s3), \
                patch.object(worker, "load_request_manifest", side_effect=error), \
                patch.dict("os.environ", {"RAW_BUCKET": "raw", "CLEANED_BUCKET": "cleaned"}), \
                self.assertLogs(level="ERROR"):
            worker.main(argv)

    def test_invalid_input_exits_without_retry_code(self):
        for error in (ValueError("Request manifest SHA-256 mismatch"),
                      ClientError({"Error": {"Code": "NoSuchVersion"}}, "GetObject")):
            with self.subTest(error=error), self.assertRaises(SystemExit) as raised:
                self.run_main(error)
            self.assertEqual(raised.exception.code, worker.INVALID_INPUT_EXIT)

    def test_transient_aws_errors_propagate_for_a_fresh_attempt(self):
        for code in ("SlowDown", "AccessDenied", "InternalError"):
            with self.subTest(code=code), self.assertRaises(ClientError):
                with patch.object(worker, "aws_client", return_value=self.s3), \
                        patch.object(worker, "load_request_manifest",
                                     side_effect=ClientError({"Error": {"Code": code}}, "GetObject")), \
                        patch.dict("os.environ", {"RAW_BUCKET": "raw", "CLEANED_BUCKET": "cleaned"}):
                    worker.main(["verify", "--run-id", "test-run", "--dataset", "clinical",
                                 "--manifest-uri", self.request["manifest_uri"], "--manifest-version", "1",
                                 "--manifest-sha256", "0" * 64, "--attempt-id", self.attempt])


if __name__ == "__main__":
    unittest.main()
