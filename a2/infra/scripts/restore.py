"""Repair and verify run records in buckets restored from AWS Backup.

AWS Backup restores every object version but gives each one a new version ID, and a
restore into new buckets changes their names. Run manifests and success records pin
both, so after a restore they point at objects that no longer exist under those IDs.
`remap` rewrites each control document as a new version that points at the restored
objects, matched by key and SHA-256; `verify` checks every accepted run end to end.
Adapted from the reference-rewrite design of the earlier recovery script.
"""

import argparse
import base64
from contextlib import closing
import hashlib
import json
import re

from a2.infra.worker.workflow_worker import aws_client, json_bytes, split_uri
from a2.pipelines.shared.config import PROJECT_ROOT
from .s3_runtime import aws_credentials, command_json


LAYERS = ("raw", "cleaned")
CONTROL_KEYS = {
    "raw": re.compile(r"uploads/[^/]+/request\.json"),
    "cleaned": re.compile(r"runs/[^/]+/(SUCCESS\.json|attempts/[^/]+/(processed|verified)\.json)"),
}


class NotReady(Exception):
    """A document references a control document that has not been rewritten yet."""


def pinned_bucket_names(environment):
    """The environment's original bucket names, which the restored records still reference."""
    path = PROJECT_ROOT / f"a2/infra/envs/{environment}/recovery.auto.tfvars.json"
    names = json.loads(path.read_text(encoding="utf-8"))["data_bucket_names"]
    if set(names) != set(LAYERS):
        raise ValueError(f"{path}: expected raw and cleaned bucket names")
    return names


def read_object(s3, bucket, key, version_id=None):
    options = {"Bucket": bucket, "Key": key, **({"VersionId": version_id} if version_id else {})}
    with closing(s3.get_object(**options)["Body"]) as body:
        return body.read()


def object_sha256(s3, bucket, key, version_id):
    """SHA-256 of one version, from S3's stored full-object checksum when present."""
    head = s3.head_object(Bucket=bucket, Key=key, VersionId=version_id, ChecksumMode="ENABLED")
    stored = head.get("ChecksumSHA256")
    if stored and "-" not in stored and head.get("ChecksumType", "FULL_OBJECT") == "FULL_OBJECT":
        return base64.b64decode(stored).hex(), head["ContentLength"]
    content = read_object(s3, bucket, key, version_id)
    return hashlib.sha256(content).hexdigest(), len(content)


class Restored:
    """Index of the restored buckets: control documents and content-addressed versions."""

    def __init__(self, s3, source, target):
        self.s3, self.source, self.target = s3, source, target
        self.layer_of = {name: layer for layer, name in source.items()}
        self.layer_of.update({name: layer for layer, name in target.items()})
        self.hashes = {}
        self.controls = {}
        for layer in LAYERS:
            for page in s3.get_paginator("list_objects_v2").paginate(Bucket=target[layer]):
                for item in page.get("Contents", []):
                    if CONTROL_KEYS[layer].fullmatch(item["Key"]):
                        self.controls[(layer, item["Key"])] = None

    def find_version(self, layer, key, sha256, size):
        """A restored version of key with exactly this content, or an error."""
        bucket = self.target[layer]
        if (layer, key) not in self.hashes:
            versions = []
            for page in self.s3.get_paginator("list_object_versions").paginate(Bucket=bucket, Prefix=key):
                versions += [entry for entry in page.get("Versions", []) if entry["Key"] == key]
            self.hashes[(layer, key)] = {"versions": versions, "known": {}}
        entry = self.hashes[(layer, key)]
        for version in entry["versions"]:
            if version["Size"] != size:
                continue
            version_id = version["VersionId"]
            if version_id not in entry["known"]:
                entry["known"][version_id] = object_sha256(self.s3, bucket, key, version_id)[0]
            if entry["known"][version_id] == sha256:
                return version_id
        raise ValueError(f"No restored version of s3://{bucket}/{key} has SHA-256 {sha256}")

    def target_uri(self, uri):
        bucket, key = split_uri(uri)
        layer = self.layer_of.get(bucket)
        if layer is None:
            raise ValueError(f"Reference points outside the environment's buckets: {uri}")
        return layer, key, f"s3://{self.target[layer]}/{key}"

    def resolve(self, uri, sha256, size):
        """New (uri, version, sha256, size) for one pinned reference."""
        layer, key, uri = self.target_uri(uri)
        if (layer, key) in self.controls:
            rewritten = self.controls[(layer, key)]
            if rewritten is None:
                raise NotReady(key)
            if (rewritten["source_sha256"], rewritten["source_size"]) != (sha256, size):
                raise ValueError(f"Restored {uri} does not match the SHA-256 its reference pins")
            return uri, rewritten["version_id"], rewritten["sha256"], rewritten["size"]
        return uri, self.find_version(layer, key, sha256, size), sha256, size


def rewrite(value, restored):
    """Copy of a control document whose pinned references name the restored objects."""
    if isinstance(value, list):
        return [rewrite(item, restored) for item in value]
    if isinstance(value, str) and value.startswith("s3://"):
        bucket, _, rest = value[5:].partition("/")
        layer = restored.layer_of.get(bucket)
        return value if layer is None else f"s3://{restored.target[layer]}/{rest}"
    if not isinstance(value, dict):
        return value
    document = {name: rewrite(item, restored) for name, item in value.items()}
    if {"uri", "version_id", "sha256", "size"} <= value.keys():
        document["uri"], document["version_id"], document["sha256"], document["size"] = restored.resolve(
            value["uri"], value["sha256"], value["size"])
    if {"manifest_uri", "manifest_version", "manifest_sha256"} <= value.keys():
        layer, key, uri = restored.target_uri(value["manifest_uri"])
        if (layer, key) not in restored.controls:
            raise ValueError(f"Restored buckets have no {uri}")
        manifest = restored.controls[(layer, key)]
        if manifest is None:
            raise NotReady(key)
        if manifest["source_sha256"] != value["manifest_sha256"]:
            raise ValueError(f"Restored {uri} does not match the SHA-256 its reference pins")
        document["manifest_version"], document["manifest_sha256"] = manifest["version_id"], manifest["sha256"]
    if "raw_uri" in value and isinstance(value.get("files"), list):
        _, prefix = split_uri(document["raw_uri"])
        files = []
        for entry in value["files"]:
            version = restored.find_version("raw", f"{prefix}/{entry['path']}", entry["sha256"], entry["size"])
            files.append({**entry, "version_id": version})
        document["files"] = files
    return document


def remap(s3, source, target, apply=False):
    """Rewrite every control document in dependency order; returns the version map."""
    restored = Restored(s3, source, target)
    originals = {}
    for (layer, key) in restored.controls:
        content = read_object(s3, target[layer], key)
        originals[(layer, key)] = (json.loads(content), hashlib.sha256(content).hexdigest(), len(content))
    pending = set(originals)
    while pending:
        progress = []
        for layer, key in sorted(pending):
            document, source_sha256, source_size = originals[(layer, key)]
            try:
                content = json_bytes(rewrite(document, restored))
            except NotReady:
                continue
            version_id = "(dry run)"
            if apply:
                response = s3.put_object(Bucket=target[layer], Key=key, Body=content, ContentType="application/json")
                version_id = response.get("VersionId")
                if version_id in (None, "", "null"):
                    raise ValueError(f"Restored bucket {target[layer]} must have versioning enabled")
            restored.controls[(layer, key)] = {
                "version_id": version_id, "sha256": hashlib.sha256(content).hexdigest(), "size": len(content),
                "source_sha256": source_sha256, "source_size": source_size}
            progress.append((layer, key))
        if not progress:
            raise ValueError(f"Unresolvable control-document references: {sorted(pending)[:5]}")
        pending.difference_update(progress)
    return {"applied": apply, "control_documents": len(restored.controls),
            "data_versions_matched": sum(len(entry["known"]) for entry in restored.hashes.values()),
            "rewritten": [{"layer": layer, "key": key, "version_id": value["version_id"]}
                          for (layer, key), value in sorted(restored.controls.items())]}


def verify(s3, target):
    """Every accepted run's pinned references resolve to restored objects with matching content."""
    checked, runs = set(), 0

    def check(uri, version_id, sha256, size):
        bucket, key = split_uri(uri)
        if bucket not in target.values():
            raise ValueError(f"Reference names a bucket other than the restored ones: {uri}")
        if (bucket, key, version_id) in checked:
            return
        if object_sha256(s3, bucket, key, version_id) != (sha256, size):
            raise ValueError(f"Restored object does not match its pinned SHA-256 and size: {uri}?versionId={version_id}")
        checked.add((bucket, key, version_id))
        if CONTROL_KEYS["raw" if bucket == target["raw"] else "cleaned"].fullmatch(key):
            walk(json.loads(read_object(s3, bucket, key, version_id)))

    def walk(value):
        if isinstance(value, list):
            for item in value:
                walk(item)
        if not isinstance(value, dict):
            return
        if {"uri", "version_id", "sha256", "size"} <= value.keys():
            check(value["uri"], value["version_id"], value["sha256"], value["size"])
        if {"manifest_uri", "manifest_version", "manifest_sha256"} <= value.keys():
            bucket, key = split_uri(value["manifest_uri"])
            size = s3.head_object(Bucket=bucket, Key=key, VersionId=value["manifest_version"])["ContentLength"]
            check(value["manifest_uri"], value["manifest_version"], value["manifest_sha256"], size)
        if "raw_uri" in value and isinstance(value.get("files"), list):
            bucket, prefix = split_uri(value["raw_uri"])
            for entry in value["files"]:
                check(f"s3://{bucket}/{prefix}/{entry['path']}", entry["version_id"], entry["sha256"], entry["size"])
        for item in value.values():
            walk(item)

    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=target["cleaned"], Prefix="runs/"):
        for item in page.get("Contents", []):
            if re.fullmatch(r"runs/[^/]+/SUCCESS\.json", item["Key"]):
                walk(json.loads(read_object(s3, target["cleaned"], item["Key"])))
                runs += 1
    return {"accepted_runs": runs, "objects_verified": len(checked)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("remap", "verify"))
    parser.add_argument("--environment", choices=("dev", "prod"), required=True,
                        help="Environment whose pinned bucket names the restored records reference")
    parser.add_argument("--target-raw", required=True, help="Restored raw bucket")
    parser.add_argument("--target-cleaned", required=True, help="Restored cleaned bucket")
    parser.add_argument("--apply", action="store_true", help="remap: write the rewritten documents (default: dry run)")
    args = parser.parse_args(argv)
    source = pinned_bucket_names(args.environment)
    target = {"raw": args.target_raw, "cleaned": args.target_cleaned}
    if target["cleaned"] == source["cleaned"]:
        parser.error("Restore into new buckets: the live cleaned bucket refuses rewritten SUCCESS.json versions")
    region = command_json("terraform", "-chdir=a2/infra/foundation", "output", "-json")["region"]["value"]
    with aws_credentials(region):
        s3 = aws_client("s3")
        result = remap(s3, source, target, args.apply) if args.command == "remap" else verify(s3, target)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
