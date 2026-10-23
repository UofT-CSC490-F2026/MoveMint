"""Development runner checks using fake credentials and local storage, never AWS."""

from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import pyarrow.fs as fs

from a2.infra.scripts import run_pipeline_s3, s3_runtime, verify_pipeline_s3
from a2.infra.scripts.verify_pipeline_s3 import local_source_files, verify_clinical as verify_outputs
from a2.infra.scripts.configure_backend import migration_flags


class StorageTests(unittest.TestCase):
    def test_backend_migration_never_overwrites_remote_or_abandons_existing_state(self):
        with self.assertRaisesRegex(ValueError, "Both local and remote"):
            migration_flags({}, "state", "dev", remote_exists=True, has_local=True)
        with self.assertRaisesRegex(ValueError, "points elsewhere"):
            migration_flags({"type": "s3", "config": {"bucket": "other", "key": "dev"}},
                            "state", "dev", remote_exists=False, has_local=False)
        self.assertIn("-migrate-state", migration_flags({}, "state", "dev", remote_exists=False, has_local=True))
        self.assertEqual(migration_flags({"type": "s3", "config": {"bucket": "state", "key": "dev"}},
                                        "state", "dev", remote_exists=True, has_local=True), ["-reconfigure"])

    def responses(self, raw_region="us-east-2", cleaned_region="us-east-2"):
        return [{"Account": "test-account"},
                {"raw": "movemint-dev-raw-test", "cleaned": "movemint-dev-cleaned-test"},
                {"LocationConstraint": raw_region}, {"LocationConstraint": cleaned_region},
                {"AccessKeyId": "fake-access", "SecretAccessKey": "fake-secret", "SessionToken": "fake-token"}]

    def test_credentials_restored_on_success_and_failure(self):
        original = {"AWS_ACCESS_KEY_ID": "original", "AWS_REGION": "original-region"}
        for fail in (False, True):
            with self.subTest(fail=fail), patch.dict(os.environ, original, clear=True), \
                 patch.object(s3_runtime, "command_json", side_effect=self.responses()) as command:
                try:
                    with s3_runtime.development_storage() as storage:
                        self.assertEqual(storage.region, "us-east-2")
                        self.assertEqual(os.environ["AWS_ACCESS_KEY_ID"], "fake-access")
                        self.assertEqual(os.environ["AWS_SESSION_TOKEN"], "fake-token")
                        self.assertEqual(os.environ["AWS_DEFAULT_REGION"], "us-east-2")
                        if fail:
                            raise RuntimeError("pipeline failed")
                except RuntimeError:
                    self.assertTrue(fail)
                self.assertEqual(dict(os.environ), original)
                self.assertEqual(command.call_count, 5)
                self.assertIn("--expected-bucket-owner", command.call_args_list[2].args)
                self.assertIn("test-account", command.call_args_list[2].args)

    def test_legacy_regions_and_empty_session_token(self):
        for region, expected in ((None, "us-east-1"), ("EU", "eu-west-1")):
            responses = self.responses(region, region)
            responses[-1].pop("SessionToken")
            with self.subTest(region=region), patch.dict(os.environ, {"AWS_SESSION_TOKEN": "old"}, clear=True), \
                 patch.object(s3_runtime, "command_json", side_effect=responses):
                with s3_runtime.development_storage() as storage:
                    self.assertEqual(storage.region, expected)
                    self.assertEqual(os.environ["AWS_SESSION_TOKEN"], "")
                self.assertEqual(os.environ["AWS_SESSION_TOKEN"], "old")

    def test_invalid_storage_or_credentials_never_enters_run(self):
        bad_name = self.responses()
        bad_name[1]["raw"] = "movemint-prod-raw-test"
        bad_credentials = self.responses()
        bad_credentials[-1] = {"AccessKeyId": "fake-access"}
        for responses in (bad_name, self.responses("us-east-1", "us-east-2"), bad_credentials):
            with self.subTest(responses=responses), patch.dict(os.environ, {}, clear=True), \
                 patch.object(s3_runtime, "command_json", side_effect=responses):
                with self.assertRaises(ValueError):
                    with s3_runtime.development_storage():
                        self.fail("Invalid storage must not start a run")
                self.assertEqual(dict(os.environ), {})

    def test_new_run_prefixes_are_unique_and_dataset_specific(self):
        storage = s3_runtime.DevelopmentStorage("raw", "cleaned", "us-east-2")
        first = storage.locations("clinical", "UI-PRMD/Segmented")
        second = storage.locations("clinical", "UI-PRMD/Segmented")
        self.assertNotEqual(first[0], second[0])
        self.assertEqual(first[1], f"s3://raw/uploads/{first[0]}/UI-PRMD/Segmented")
        self.assertEqual(first[2], f"s3://cleaned/runs/{first[0]}")


class DispatcherTests(unittest.TestCase):
    def test_all_preflights_both_then_runs_in_order_with_one_storage_context(self):
        events = []
        def prepare(name):
            events.append("prepare " + name)
            return name
        def run(storage, inputs):
            events.append("run " + inputs)
            return {"dataset": inputs}
        with patch.object(run_pipeline_s3, "prepare_clinical_inputs", side_effect=lambda: prepare("clinical")), \
             patch.object(run_pipeline_s3, "prepare_youtube_inputs", side_effect=lambda: prepare("youtube")), \
             patch.object(run_pipeline_s3, "run_clinical", side_effect=run) as clinical, \
             patch.object(run_pipeline_s3, "run_youtube", side_effect=run) as youtube, \
             patch.object(run_pipeline_s3, "development_storage") as context, \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(run_pipeline_s3.main(["all"]), 0)
        self.assertEqual(events, ["prepare clinical", "prepare youtube", "run clinical", "run youtube"])
        context.assert_called_once_with()
        storage = context.return_value.__enter__.return_value
        clinical.assert_called_once_with(storage, "clinical")
        youtube.assert_called_once_with(storage, "youtube")
        self.assertIn('"dataset": "clinical"', output.getvalue())
        self.assertIn('"dataset": "youtube"', output.getvalue())

    def test_clinical_does_not_prepare_or_run_youtube(self):
        with patch.object(run_pipeline_s3, "prepare_clinical_inputs"), \
             patch.object(run_pipeline_s3, "prepare_youtube_inputs") as prepare_youtube, \
             patch.object(run_pipeline_s3, "run_clinical", return_value={"verified": True}), \
             patch.object(run_pipeline_s3, "run_youtube") as youtube, \
             patch.object(run_pipeline_s3, "development_storage"), redirect_stdout(io.StringIO()):
            self.assertEqual(run_pipeline_s3.main(["clinical"]), 0)
        prepare_youtube.assert_not_called()
        youtube.assert_not_called()

    def test_failed_preflight_makes_no_connection_or_upload(self):
        with patch.object(run_pipeline_s3, "prepare_clinical_inputs"), \
             patch.object(run_pipeline_s3, "prepare_youtube_inputs", side_effect=FileNotFoundError("missing model")), \
             patch.object(run_pipeline_s3, "run_clinical") as clinical, \
             patch.object(run_pipeline_s3, "run_youtube") as youtube, \
             patch.object(run_pipeline_s3, "development_storage") as context, self.assertLogs(level="ERROR"):
            self.assertEqual(run_pipeline_s3.main(["all"]), 1)
        context.assert_not_called()
        clinical.assert_not_called()
        youtube.assert_not_called()

    def test_pipeline_failure_stops_later_jobs_and_exits_context(self):
        with patch.object(run_pipeline_s3, "prepare_clinical_inputs"), \
             patch.object(run_pipeline_s3, "prepare_youtube_inputs"), \
             patch.object(run_pipeline_s3, "run_clinical", side_effect=RuntimeError("processing failed")), \
             patch.object(run_pipeline_s3, "run_youtube") as youtube, \
             patch.object(run_pipeline_s3, "development_storage") as context, self.assertLogs(level="ERROR"):
            self.assertEqual(run_pipeline_s3.main(["all"]), 1)
        youtube.assert_not_called()
        context.return_value.__exit__.assert_called_once()

class DatasetRunnerTests(unittest.TestCase):
    def task_settings(self):
        return {"region": "us-east-2", "cluster_arn": "cluster", "task_definition_arn": "definition:1",
                "subnet_ids": ["subnet-one"], "security_group_id": "sg-one", "assign_public_ip": "ENABLED",
                "log_group": "/movemint/dev/clinical"}

    def test_fargate_request_uses_explicit_paths_without_exported_credentials(self):
        request = run_pipeline_s3.clinical_task_request(self.task_settings(), "s3://raw/uploads/run", "s3://cleaned/runs/run")
        self.assertEqual(request["launchType"], "FARGATE")
        self.assertEqual(request["taskDefinition"], "definition:1")
        override = request["overrides"]["containerOverrides"][0]
        self.assertEqual(override["command"][:3], ["s3://raw/uploads/run", "--output", "s3://cleaned/runs/run"])
        self.assertIn("--env-only", override["command"])
        self.assertNotIn("environment", override)
        with self.assertRaisesRegex(ValueError, "No clinical task definition"):
            run_pipeline_s3.clinical_task_request({"task_definition_arn": None}, "raw", "cleaned")

    def test_fargate_failure_is_not_reported_as_success(self):
        for responses in ([{"failures": [{"reason": "capacity"}]}],
                          [{"tasks": [{"taskArn": "task-one"}]},
                           {"tasks": [{"lastStatus": "STOPPED", "stoppedReason": "error", "containers": [{"exitCode": 1}]}]}]):
            with self.subTest(responses=responses), \
                 patch.object(run_pipeline_s3, "command_json", side_effect=responses), \
                 patch.object(run_pipeline_s3.subprocess, "run"), redirect_stdout(io.StringIO()), \
                 self.assertRaises(RuntimeError):
                run_pipeline_s3.execute_clinical_fargate(self.task_settings(), {})

    def test_fargate_runs_processing_remotely_then_verifies_outputs(self):
        storage = MagicMock(region="us-east-2")
        storage.locations.return_value = ("clinical-remote", "s3://raw/uploads/run", "s3://cleaned/runs/run")
        settings = {**self.task_settings(), "image": "repo@sha256:digest"}
        with patch.object(run_pipeline_s3, "command_json", return_value=settings), \
             patch.object(run_pipeline_s3, "upload_files") as upload, \
             patch.object(run_pipeline_s3, "run_clinical_pipeline") as local, \
             patch.object(run_pipeline_s3, "execute_clinical_fargate", return_value="task-one") as remote, \
             patch.object(run_pipeline_s3, "verify_clinical", return_value={"verified": True}) as verify:
            summary = run_pipeline_s3.run_clinical(storage, {}, execution="fargate")
        local.assert_not_called()
        remote.assert_called_once()
        verify.assert_called_once()
        upload.assert_called_once()
        self.assertEqual(summary["task_arn"], "task-one")
        self.assertTrue(summary["verified"])

    def test_combined_verifier_cli_selects_dataset(self):
        options = ["--raw", "s3://raw/run", "--cleaned", "s3://cleaned/run", "--local-source", "source"]
        for name in ("clinical", "youtube"):
            extra = ["--manifest", "manifest.json"] if name == "youtube" else []
            with self.subTest(dataset=name), \
                 patch.object(verify_pipeline_s3, "verify_clinical", return_value={"dataset": "clinical"}) as clinical, \
                 patch.object(verify_pipeline_s3, "verify_youtube", return_value={"dataset": "youtube"}) as youtube, \
                 redirect_stdout(io.StringIO()) as output:
                verify_pipeline_s3.main([name, *options, *extra])
                selected, other = (clinical, youtube) if name == "clinical" else (youtube, clinical)
                selected.assert_called_once()
                other.assert_not_called()
                self.assertEqual(selected.call_args.kwargs["raw"], "s3://raw/run")
                self.assertIn(f'"dataset": "{name}"', output.getvalue())

    def test_youtube_verifier_requires_manifest_before_reading_storage(self):
        with patch.object(verify_pipeline_s3, "verify_youtube") as verify, \
             patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit) as error:
            verify_pipeline_s3.main(["youtube", "--raw", "s3://raw/run", "--cleaned", "s3://cleaned/run",
                                     "--local-source", "source"])
        self.assertEqual(error.exception.code, 2)
        verify.assert_not_called()

    def test_clinical_upload_processing_and_independent_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            raw, cleaned = "s3://raw/clinical", "s3://cleaned/run"
            for folder, kind in (("Positions", "positions"), ("Angles", "angles")):
                local = source / "Kinect" / folder
                local.mkdir(parents=True)
                (root / "raw/clinical/Kinect" / folder).mkdir(parents=True)
                (local / f"m05_s01_e01_{kind}.txt").write_text((" ".join(["0"] * 66) + "\n") * 3)
                (local / f"m01_s01_e01_{kind}.txt").write_text("ignored")
            (source / "Vicon").mkdir()
            (source / "Vicon/m05_other.txt").write_text("ignored")

            def resolve(location, filesystem=None):
                location = str(location)
                path = str(root / location.removeprefix("s3://")) if location.startswith("s3://") else location
                return fs.LocalFileSystem(), path

            storage = MagicMock(region="us-east-2")
            storage.locations.return_value = ("clinical-test", raw, cleaned)
            with patch.object(run_pipeline_s3, "CLINICAL_DIRECTORY", source), \
                 patch("a2.infra.scripts.s3_runtime.resolve_filesystem", side_effect=resolve), \
                 patch("a2.infra.scripts.verify_pipeline_s3.resolve_filesystem", side_effect=resolve), \
                 patch("a2.pipelines.adapters.ui_prmd.resolve_filesystem", side_effect=resolve), \
                 patch("a2.pipelines.shared.dataset_mapper.resolve_filesystem", side_effect=resolve), \
                 redirect_stdout(io.StringIO()):
                inputs = run_pipeline_s3.prepare_clinical_inputs()
                self.assertEqual(len(inputs), 2)
                summary = run_pipeline_s3.run_clinical(storage, inputs)
                self.assertEqual(summary["rows"], {"recordings": 1, "pose_frames": 3, "rep_annotations": 1})
                self.assertEqual(summary["uploaded_files_verified_sha256"], 2)
                self.assertEqual(summary["run_id"], "clinical-test")
                remote = root / "raw/clinical/Kinect/Positions/m05_s01_e01_positions.txt"
                remote.write_text("corrupt")
                with self.assertRaisesRegex(ValueError, "Uploaded bytes differ"):
                    verify_outputs(raw=raw, cleaned=cleaned, local_source=source)
            with self.assertRaisesRegex(ValueError, "No local sit-to-stand"):
                local_source_files(root / "missing")

    def test_youtube_reuses_pipeline_and_passes_inference_to_verifier(self):
        storage = MagicMock(region="us-east-2")
        storage.locations.return_value = ("youtube-test", "s3://raw/youtube", "s3://cleaned/run")
        with patch.object(run_pipeline_s3, "upload_files") as upload, \
             patch.object(run_pipeline_s3, "run_youtube_pipeline") as process, \
             patch.object(run_pipeline_s3, "verify_youtube", return_value={"verified": True}) as verify:
            inputs = {"manifest.json": Path("manifest.json")}
            summary = run_pipeline_s3.run_youtube(storage, inputs)
        upload.assert_called_once_with(inputs, "s3://raw/youtube")
        self.assertEqual(process.call_args.args[0].input_uri, "s3://raw/youtube")
        self.assertEqual(process.call_args.kwargs["manifest"], "s3://raw/youtube/manifest.json")
        self.assertIs(verify.call_args.kwargs["expected_pose_frames"], process.return_value.pose_frames)
        self.assertTrue(summary["verified"])


if __name__ == "__main__":
    unittest.main()
