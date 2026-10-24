"""Recovery reference-rewrite and environment selection contracts."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from a2.infra.scripts import empty_environment, recovery, s3_runtime


class RecoveryContractTests(unittest.TestCase):
    def setUp(self):
        self.buckets = {"raw": "movemint-prod-raw-test", "cleaned": "movemint-prod-cleaned-test"}
        self.mapping = {}

    def map(self, layer, key, old, new):
        bucket = self.buckets[layer]
        self.mapping[(layer, bucket, key, old)] = {"target_version_id": new}

    def item(self, layer, key):
        return {"layer": layer, "source_bucket": self.buckets[layer], "key": key,
                "source_version_id": "control-v1"}

    def test_manifest_source_versions_are_remapped(self):
        source_key = "uploads/run/sources/input.txt"
        self.map("raw", source_key, "source-v1", "source-restored")
        document = {"raw_uri": f"s3://{self.buckets['raw']}/uploads/run/sources",
                    "files": [{"path": "input.txt", "version_id": "source-v1"}]}
        rewritten = json.loads(recovery.rewrite_control(
            self.item("raw", "uploads/run/request.json"), json.dumps(document), self.mapping, self.buckets))
        self.assertEqual(rewritten["files"][0]["version_id"], "source-restored")

    def test_success_graph_versions_are_remapped(self):
        request_key = "uploads/run/request.json"
        output_key = "runs/run/attempts/a/ui_prmd/recordings.parquet"
        report_key = "runs/run/attempts/a/verified.json"
        self.map("raw", request_key, "manifest-v1", "manifest-restored")
        self.map("cleaned", output_key, "output-v1", "output-restored")
        self.map("cleaned", report_key, "report-v1", "report-restored")
        document = {
            "request": {"manifest_uri": f"s3://{self.buckets['raw']}/{request_key}",
                        "manifest_version": "manifest-v1"},
            "outputs": {"recordings": {"uri": f"s3://{self.buckets['cleaned']}/{output_key}",
                                         "version_id": "output-v1"}},
            "verification": {"uri": f"s3://{self.buckets['cleaned']}/{report_key}",
                             "version_id": "report-v1"},
        }
        rewritten = json.loads(recovery.rewrite_control(
            self.item("cleaned", "runs/run/SUCCESS.json"), json.dumps(document), self.mapping, self.buckets))
        self.assertEqual(rewritten["request"]["manifest_version"], "manifest-restored")
        self.assertEqual(rewritten["outputs"]["recordings"]["version_id"], "output-restored")
        self.assertEqual(rewritten["verification"]["version_id"], "report-restored")

    def test_missing_dependency_and_bucket_change_fail_closed(self):
        document = {"request": {"manifest_uri": f"s3://{self.buckets['raw']}/uploads/run/request.json",
                                "manifest_version": "missing"}}
        with self.assertRaisesRegex(ValueError, "missing dependency"):
            recovery.rewrite_control(self.item("cleaned", "runs/run/SUCCESS.json"),
                                     json.dumps(document), self.mapping, self.buckets)
        manifest = {"source_buckets": self.buckets}
        with self.assertRaisesRegex(ValueError, "bucket names differ"):
            recovery.restore_snapshot(None, "recovery", manifest,
                                      {"raw": "different", "cleaned": self.buckets["cleaned"]})

    def test_control_documents_restore_in_dependency_order(self):
        items = [self.item("cleaned", "runs/run/SUCCESS.json"),
                 self.item("cleaned", "runs/run/attempts/a/verified.json"),
                 self.item("raw", "uploads/run/request.json"),
                 self.item("cleaned", "runs/run/attempts/a/table.parquet")]
        self.assertEqual([recovery.control_rank(item) for item in items], [4, 3, 1, 0])

    @patch("a2.infra.scripts.s3_runtime.aws_credentials")
    @patch("a2.infra.scripts.s3_runtime.command_json")
    def test_environment_discovery_uses_explicit_prod_root(self, command, credentials):
        command.side_effect = [
            {"Account": "123"},
            {"raw": self.buckets["raw"], "cleaned": self.buckets["cleaned"]},
            {"LocationConstraint": "us-east-2"},
            {"LocationConstraint": "us-east-2"},
        ]
        credentials.return_value.__enter__.return_value = None
        with s3_runtime.environment_storage("prod") as storage:
            self.assertEqual(storage.environment, "prod")
        self.assertIn("-chdir=a2/infra/envs/prod", command.call_args_list[1].args)

    def test_versioned_bucket_deletion_includes_versions_and_markers(self):
        class Pages:
            def __init__(self, owner):
                self.owner = owner

            def paginate(self, **options):
                if options.get("PaginationConfig"):
                    return iter([{}] if self.owner.deleted else [{"Versions": [{"Key": "a", "VersionId": "1"}]}])
                if self.owner.deleted:
                    return iter([{}])
                return iter([{"Versions": [{"Key": "a", "VersionId": "1"}],
                              "DeleteMarkers": [{"Key": "b", "VersionId": "2"}]}])

        class S3:
            deleted = False

            def get_paginator(self, name):
                self.assert_name = name
                return Pages(self)

            def delete_objects(self, **options):
                self.deleted = True
                self.objects = options["Delete"]["Objects"]
                return {}

        s3 = S3()
        self.assertEqual(empty_environment.empty_versioned_bucket(s3, "bucket"), 2)
        self.assertEqual(s3.objects, [{"Key": "a", "VersionId": "1"},
                                      {"Key": "b", "VersionId": "2"}])

    def test_bucket_name_pin_is_repeatable_but_refuses_different_names(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "recovery.auto.tfvars.json"
            with patch.object(recovery, "Path", return_value=target):
                recovery.pin_bucket_names("prod", self.buckets)
                recovery.pin_bucket_names("prod", self.buckets)
                self.assertEqual(json.loads(target.read_text()), {"data_bucket_names": self.buckets})
                with self.assertRaisesRegex(ValueError, "different pinned bucket names"):
                    recovery.pin_bucket_names("prod", {**self.buckets, "raw": "changed"})


if __name__ == "__main__":
    unittest.main()
