"""Restore remapping contracts against an in-memory versioned S3; no AWS needed."""

from contextlib import closing
import hashlib
import io
import json
import unittest
from unittest.mock import patch

from a2.infra.scripts import restore
from a2.infra.worker.workflow_worker import json_bytes


class VersionedS3:
    """Enough of S3 for restore: versioned puts, reads, heads, listings and paginators."""

    def __init__(self):
        self.versions = {}
        self.counter = 0

    def put_object(self, Bucket, Key, Body, **options):
        self.counter += 1
        version_id = f"v{self.counter}"
        self.versions.setdefault((Bucket, Key), []).append((version_id, bytes(Body)))
        return {"VersionId": version_id}

    def content(self, bucket, key, version_id=None):
        versions = self.versions[(bucket, key)]
        if version_id is None:
            return versions[-1][1]
        return next(content for version, content in versions if version == version_id)

    def get_object(self, Bucket, Key, VersionId=None):
        return {"Body": io.BytesIO(self.content(Bucket, Key, VersionId))}

    def head_object(self, Bucket, Key, VersionId=None, **options):
        return {"ContentLength": len(self.content(Bucket, Key, VersionId))}

    def get_paginator(self, name):
        s3 = self

        class Paginator:
            def paginate(self, Bucket, Prefix=""):
                keys = sorted(key for bucket, key in s3.versions if bucket == Bucket and key.startswith(Prefix))
                if name == "list_objects_v2":
                    return [{"Contents": [{"Key": key} for key in keys]}]
                return [{"Versions": [{"Key": key, "VersionId": version, "Size": len(content)}
                                      for key in keys for version, content in s3.versions[(Bucket, key)]]}]
        return Paginator()


def reference(s3, bucket, key, version_id):
    content = s3.content(bucket, key, version_id)
    return {"uri": f"s3://{bucket}/{key}", "version_id": version_id,
            "sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}


class RestoreTests(unittest.TestCase):
    source = {"raw": "movemint-dev-raw-old", "cleaned": "movemint-dev-cleaned-old"}
    target = {"raw": "movemint-dev-raw-restored", "cleaned": "movemint-dev-cleaned-restored"}

    def setUp(self):
        self.s3 = s3 = VersionedS3()
        raw, cleaned = self.source["raw"], self.source["cleaned"]
        # An overwritten source keeps an older version that the manifest still pins.
        pinned = s3.put_object(Bucket=raw, Key="uploads/silver-1/sources/a.txt", Body=b"pinned")["VersionId"]
        s3.put_object(Bucket=raw, Key="uploads/silver-1/sources/a.txt", Body=b"later")
        manifest = {"run_id": "silver-1", "raw_uri": f"s3://{raw}/uploads/silver-1/sources",
                    "files": [{"path": "a.txt", "version_id": pinned, "sha256": hashlib.sha256(b"pinned").hexdigest(),
                               "size": 6}]}
        self.silver = self.accepted_run(raw, cleaned, "silver-1", manifest)
        gold = {"run_id": "gold-1", "silver_runs": [self.silver]}
        self.accepted_run(raw, cleaned, "gold-1", gold)

    def accepted_run(self, raw, cleaned, run_id, manifest):
        """Write one accepted run the way the workflow does; returns its SUCCESS.json reference."""
        s3 = self.s3
        manifest_key = f"uploads/{run_id}/request.json"
        manifest_bytes = json_bytes(manifest)
        manifest_version = s3.put_object(Bucket=raw, Key=manifest_key, Body=manifest_bytes)["VersionId"]
        request = {"run_id": run_id, "manifest_uri": f"s3://{raw}/{manifest_key}",
                   "manifest_version": manifest_version, "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest()}
        table_key = f"runs/{run_id}/attempts/a/table.parquet"
        outputs = {"table": reference(s3, cleaned, table_key,
                                      s3.put_object(Bucket=cleaned, Key=table_key, Body=run_id.encode())["VersionId"])}
        verified_key = f"runs/{run_id}/attempts/a/verified.json"
        verified = s3.put_object(Bucket=cleaned, Key=verified_key,
                                 Body=json_bytes({"request": request, "outputs": outputs}))["VersionId"]
        record = {"request": request, "outputs": outputs, "verification": reference(s3, cleaned, verified_key, verified),
                  "accepted_output_uri": f"s3://{cleaned}/runs/{run_id}/attempts/a/"}
        success_key = f"runs/{run_id}/SUCCESS.json"
        return {"run_id": run_id, **reference(s3, cleaned, success_key,
                                              s3.put_object(Bucket=cleaned, Key=success_key,
                                                            Body=json_bytes(record))["VersionId"])}

    def restore(self):
        """Simulate AWS Backup: same bytes and version order, new bucket names and version IDs."""
        for layer in restore.LAYERS:
            for (bucket, key), versions in list(self.s3.versions.items()):
                if bucket == self.source[layer]:
                    for _, content in versions:
                        self.s3.put_object(Bucket=self.target[layer], Key=key, Body=content)

    def success(self, run_id):
        return json.loads(self.s3.content(self.target["cleaned"], f"runs/{run_id}/SUCCESS.json"))

    def test_restored_records_fail_verification_until_remapped(self):
        self.restore()
        with self.assertRaises(ValueError):
            restore.verify(self.s3, self.target)
        result = restore.remap(self.s3, self.source, self.target, apply=True)
        self.assertEqual(result["control_documents"], 6)
        self.assertEqual(restore.verify(self.s3, self.target)["accepted_runs"], 2)

    def test_remap_follows_dependencies_and_keeps_pinned_old_versions(self):
        self.restore()
        restore.remap(self.s3, self.source, self.target, apply=True)
        gold_request = json.loads(self.s3.content(self.target["raw"], "uploads/gold-1/request.json"))
        silver = gold_request["silver_runs"][0]
        # The gold manifest pins the rewritten silver record, not the restored original.
        self.assertEqual(silver["uri"], f"s3://{self.target['cleaned']}/runs/silver-1/SUCCESS.json")
        self.assertEqual(json.loads(self.s3.content(self.target["cleaned"], "runs/silver-1/SUCCESS.json",
                                                    silver["version_id"])), self.success("silver-1"))
        silver_manifest = json.loads(self.s3.content(self.target["raw"], "uploads/silver-1/request.json"))
        pinned = silver_manifest["files"][0]["version_id"]
        self.assertEqual(self.s3.content(self.target["raw"], "uploads/silver-1/sources/a.txt", pinned), b"pinned")
        self.assertTrue(self.success("gold-1")["accepted_output_uri"].startswith(f"s3://{self.target['cleaned']}/"))

    def test_dry_run_writes_nothing(self):
        self.restore()
        before = {key: len(versions) for key, versions in self.s3.versions.items()}
        result = restore.remap(self.s3, self.source, self.target)
        self.assertFalse(result["applied"])
        self.assertEqual({key: len(versions) for key, versions in self.s3.versions.items()}, before)

    def test_missing_or_changed_restored_data_fails_closed(self):
        self.restore()
        table = (self.target["cleaned"], "runs/silver-1/attempts/a/table.parquet")
        self.s3.versions[table] = [(version, b"corrupt!!") for version, _ in self.s3.versions[table]]
        with self.assertRaisesRegex(ValueError, "No restored version"):
            restore.remap(self.s3, self.source, self.target)

    def test_live_cleaned_bucket_is_refused(self):
        with patch.object(restore, "pinned_bucket_names", return_value=self.source), \
             self.assertRaises(SystemExit):
            restore.main(["remap", "--environment", "dev", "--target-raw", "new-raw",
                          "--target-cleaned", self.source["cleaned"]])


if __name__ == "__main__":
    unittest.main()
