"""Create, restore, and verify independent version-aware MoveMint S3 snapshots."""

import argparse
import base64
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import tempfile
from uuid import uuid4

from .s3_runtime import command_json, environment_storage
from .workflow_worker import aws_client, json_bytes, split_uri


SCHEMA_VERSION = 2
CONTROL_NAMES = {"processed.json": 2, "verified.json": 3, "SUCCESS.json": 4}


def read_bytes(s3, bucket, key, version_id=None):
    options = {"Bucket": bucket, "Key": key}
    if version_id:
        options["VersionId"] = version_id
    response = s3.get_object(**options)
    with closing(response["Body"]) as body:
        return body.read()


def sha256_object(s3, bucket, key, version_id=None):
    options = {"Bucket": bucket, "Key": key}
    if version_id:
        options["VersionId"] = version_id
    response = s3.get_object(**options)
    digest, size = hashlib.sha256(), 0
    with closing(response["Body"]) as body:
        for chunk in body.iter_chunks(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def current_objects(s3, layer, bucket):
    result = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        for item in page.get("Contents", []):
            head = s3.head_object(Bucket=bucket, Key=item["Key"])
            version = head.get("VersionId")
            if version in (None, "", "null"):
                raise ValueError(f"Versioning is required: s3://{bucket}/{item['Key']}")
            result.append(object_reference(layer, bucket, item["Key"], version, head))
    return result


def object_reference(layer, bucket, key, version_id, head=None):
    last_modified = None if head is None else head.get("LastModified")
    if hasattr(last_modified, "isoformat"):
        last_modified = last_modified.isoformat()
    return {"layer": layer, "source_bucket": bucket, "key": key,
            "source_version_id": version_id, "last_modified": last_modified}


def reference_identity(item):
    return (item["layer"], item["source_bucket"], item["key"], item["source_version_id"])


def add_exact_reference(s3, selected, layer, bucket, key, version_id):
    identity = (layer, bucket, key, version_id)
    if identity in selected:
        return selected[identity]
    head = s3.head_object(Bucket=bucket, Key=key, VersionId=version_id)
    item = object_reference(layer, bucket, key, version_id, head)
    selected[identity] = item
    return item


def object_info_reference(s3, selected, buckets, entry):
    bucket, key = split_uri(entry["uri"])
    layer = next((name for name, value in buckets.items() if value == bucket), None)
    if layer not in ("raw", "cleaned"):
        raise ValueError(f"Accepted record points outside environment buckets: {entry['uri']}")
    add_exact_reference(s3, selected, layer, bucket, key, entry["version_id"])


def collect_snapshot_scope(s3, buckets):
    """Select all live objects and every older version reachable from SUCCESS."""
    selected = {}
    for layer, bucket in buckets.items():
        for item in current_objects(s3, layer, bucket):
            selected[reference_identity(item)] = item
    # Expand every current control document, not just accepted records. This
    # keeps partial-attempt evidence restorable and catches non-current versions
    # referenced by manifests and receipts.
    processed = set()
    while True:
        pending = [item for item in selected.values()
                   if reference_identity(item) not in processed and control_rank(item)]
        if not pending:
            break
        for item in pending:
            processed.add(reference_identity(item))
            document = json.loads(read_bytes(s3, item["source_bucket"], item["key"],
                                             item["source_version_id"]))
            if item["layer"] == "raw":
                source_bucket, source_prefix = split_uri(document["raw_uri"])
                if source_bucket != buckets["raw"]:
                    raise ValueError("Manifest source prefix belongs to another environment")
                for entry in document["files"]:
                    add_exact_reference(s3, selected, "raw", source_bucket,
                                        f"{source_prefix}/{entry['path']}", entry["version_id"])
                continue
            request = document["request"]
            manifest_bucket, manifest_key = split_uri(request["manifest_uri"])
            if manifest_bucket != buckets["raw"]:
                raise ValueError("Control document manifest belongs to another environment")
            add_exact_reference(s3, selected, "raw", manifest_bucket, manifest_key,
                                request["manifest_version"])
            for entry in document.get("outputs", {}).values():
                object_info_reference(s3, selected, buckets, entry)
            for name in ("inference", "verification"):
                if name in document:
                    object_info_reference(s3, selected, buckets, document[name])
    return sorted(selected.values(), key=lambda item: reference_identity(item))


def archive_key(snapshot_prefix, item):
    identity = "\0".join(reference_identity(item)).encode()
    return f"{snapshot_prefix}/objects/{hashlib.sha256(identity).hexdigest()}"


def copy_to_archive(s3, recovery_bucket, snapshot_prefix, item):
    with tempfile.TemporaryDirectory(prefix="movemint-backup-") as directory:
        path = Path(directory) / "object"
        s3.download_file(item["source_bucket"], item["key"], str(path),
                         ExtraArgs={"VersionId": item["source_version_id"]})
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        item.update(size=path.stat().st_size, sha256=digest,
                    archive_key=archive_key(snapshot_prefix, item))
        s3.upload_file(str(path), recovery_bucket, item["archive_key"],
                       ExtraArgs={"ServerSideEncryption": "AES256", "Metadata": {
                           "source-layer": item["layer"],
                           "source-key-b64": base64.urlsafe_b64encode(item["key"].encode()).decode(),
                       }})
    actual_hash, actual_size = sha256_object(s3, recovery_bucket, item["archive_key"])
    if (actual_hash, actual_size) != (item["sha256"], item["size"]):
        raise ValueError(f"Backup verification failed: {item['layer']}/{item['key']}")


def configuration_evidence(s3, environment, state_bucket, recovery_bucket, snapshot_prefix):
    files = []
    roots = [Path(f"a2/infra/envs/{environment}"), Path("a2/infra/modules")]
    for root in roots:
        for path in sorted(root.rglob("*")):
            if (path.is_file() and ".terraform" not in path.parts
                    and path.suffix in (".tf", ".tfvars", ".hcl", ".tftpl", ".json")):
                files.append({"path": path.as_posix(), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    state_key = f"environments/{environment}/terraform.tfstate"
    head = s3.head_object(Bucket=state_bucket, Key=state_key)
    state_version = head.get("VersionId")
    if state_version in (None, "", "null"):
        raise ValueError("Independent Terraform state bucket must be versioned")
    archive = f"{snapshot_prefix}/configuration/terraform.tfstate"
    with tempfile.TemporaryDirectory(prefix="movemint-state-backup-") as directory:
        path = Path(directory) / "terraform.tfstate"
        s3.download_file(state_bucket, state_key, str(path), ExtraArgs={"VersionId": state_version})
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        size = path.stat().st_size
        s3.upload_file(str(path), recovery_bucket, archive,
                       ExtraArgs={"ServerSideEncryption": "AES256"})
    if sha256_object(s3, recovery_bucket, archive) != (digest, size):
        raise ValueError("Terraform state recovery copy failed verification")
    return {"terraform_state_uri": f"s3://{state_bucket}/{state_key}",
            "terraform_state_version_id": state_version,
            "terraform_state_archive_key": archive,
            "terraform_state_sha256": digest,
            "terraform_state_size": size,
            "repository_files": files,
            "note": "IaC is restored from version control; remote state and release images remain in the independent foundation."}


def pin_bucket_names(environment, buckets):
    path = Path(f"a2/infra/envs/{environment}/recovery.auto.tfvars.json")
    content = json.dumps({"data_bucket_names": buckets}, indent=2, sort_keys=True) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") != content:
        raise ValueError(f"Refusing to replace different pinned bucket names in {path}")
    path.write_text(content, encoding="utf-8")
    return path.as_posix()


def create_backup(s3, environment, buckets, recovery_bucket, state_bucket, workflow):
    snapshot_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    prefix = f"snapshots/{environment}/{snapshot_id}"
    objects = collect_snapshot_scope(s3, buckets)
    for index, item in enumerate(objects, start=1):
        copy_to_archive(s3, recovery_bucket, prefix, item)
        if index % 100 == 0:
            print(f"Verified {index} backup objects", flush=True)
    pinned_names_file = pin_bucket_names(environment, buckets)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "status": "COMPLETE",
        "snapshot_id": snapshot_id,
        "environment": environment,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "scope": "all current raw/cleaned objects plus non-current versions reachable from accepted SUCCESS records",
        "write_quiescence_required": True,
        "source_buckets": buckets,
        "workflow": workflow,
        "pinned_bucket_names_file": pinned_names_file,
        "configuration": configuration_evidence(s3, environment, state_bucket, recovery_bucket, prefix),
        "objects": objects,
    }
    response = s3.put_object(Bucket=recovery_bucket, Key=f"{prefix}/manifest.json",
                             Body=json_bytes(manifest), ContentType="application/json",
                             ServerSideEncryption="AES256", IfNoneMatch="*")
    return manifest, response.get("VersionId")


def load_manifest(s3, recovery_bucket, environment, snapshot_id):
    key = f"snapshots/{environment}/{snapshot_id}/manifest.json"
    manifest = json.loads(read_bytes(s3, recovery_bucket, key))
    if (manifest.get("schema_version") != SCHEMA_VERSION or manifest.get("status") != "COMPLETE"
            or manifest.get("environment") != environment or manifest.get("snapshot_id") != snapshot_id):
        raise ValueError("Snapshot manifest is incomplete, incompatible, or belongs to another environment")
    return manifest


def verify_backup(s3, recovery_bucket, manifest):
    total = 0
    for item in manifest["objects"]:
        digest, size = sha256_object(s3, recovery_bucket, item["archive_key"])
        if (digest, size) != (item["sha256"], item["size"]):
            raise ValueError(f"Corrupt archive object: {item['archive_key']}")
        total += size
    configuration = manifest["configuration"]
    state_pair = sha256_object(s3, recovery_bucket, configuration["terraform_state_archive_key"])
    if state_pair != (configuration["terraform_state_sha256"], configuration["terraform_state_size"]):
        raise ValueError("Corrupt Terraform state recovery copy")
    total += configuration["terraform_state_size"]
    return {"snapshot_id": manifest["snapshot_id"], "objects_verified": len(manifest["objects"]),
            "terraform_state_verified": True, "bytes_verified": total}


def control_rank(item):
    if item["layer"] == "raw" and item["key"].endswith("/request.json"):
        return 1
    return CONTROL_NAMES.get(item["key"].rsplit("/", 1)[-1], 0)


def mapping_key(layer, bucket, key, version_id):
    return (layer, bucket, key, version_id)


def mapped_version(mapping, layer, bucket, key, version_id):
    try:
        return mapping[mapping_key(layer, bucket, key, version_id)]["target_version_id"]
    except KeyError as error:
        raise ValueError(f"Snapshot is missing dependency {layer}: s3://{bucket}/{key}?versionId={version_id}") from error


def rewrite_request(request, mapping, buckets):
    request = deepcopy(request)
    bucket, key = split_uri(request["manifest_uri"])
    request["manifest_version"] = mapped_version(mapping, "raw", bucket, key, request["manifest_version"])
    return request


def rewrite_info(entry, mapping, buckets):
    entry = deepcopy(entry)
    bucket, key = split_uri(entry["uri"])
    layer = next((name for name, value in buckets.items() if value == bucket), None)
    if layer is None:
        raise ValueError(f"Reference points outside restored buckets: {entry['uri']}")
    entry["version_id"] = mapped_version(mapping, layer, bucket, key, entry["version_id"])
    return entry


def rewrite_control(item, content, mapping, buckets):
    document = json.loads(content)
    name = item["key"].rsplit("/", 1)[-1]
    if item["layer"] == "raw" and name == "request.json":
        raw_bucket, source_prefix = split_uri(document["raw_uri"])
        for entry in document["files"]:
            entry["version_id"] = mapped_version(mapping, "raw", raw_bucket,
                                                  f"{source_prefix}/{entry['path']}", entry["version_id"])
        return json_bytes(document)
    if name in CONTROL_NAMES:
        document["request"] = rewrite_request(document["request"], mapping, buckets)
        if "outputs" in document:
            document["outputs"] = {key: rewrite_info(value, mapping, buckets)
                                   for key, value in document["outputs"].items()}
        if "inference" in document:
            document["inference"] = rewrite_info(document["inference"], mapping, buckets)
        if "verification" in document:
            document["verification"] = rewrite_info(document["verification"], mapping, buckets)
        return json_bytes(document)
    return content


def journal_key(manifest, item):
    identity = "\0".join(reference_identity(item)).encode()
    return (f"restores/{manifest['environment']}/{manifest['snapshot_id']}/items/"
            f"{hashlib.sha256(identity).hexdigest()}.json")


def load_journal(s3, recovery_bucket, manifest, item):
    try:
        return json.loads(read_bytes(s3, recovery_bucket, journal_key(manifest, item)))
    except s3.exceptions.NoSuchKey:
        return None


def ensure_empty(s3, buckets):
    for bucket in buckets.values():
        page = next(iter(s3.get_paginator("list_object_versions").paginate(Bucket=bucket, PaginationConfig={"MaxItems": 1})))
        if page.get("Versions") or page.get("DeleteMarkers"):
            raise ValueError(f"Restore target must be empty: {bucket}; use --resume only for this snapshot")


def restore_snapshot(s3, recovery_bucket, manifest, buckets, resume=False):
    if buckets != manifest["source_buckets"]:
        raise ValueError("Recreated bucket names differ from the snapshot; restore the retained Terraform state before applying")
    if not resume:
        ensure_empty(s3, buckets)
    mapping = {}
    ordered = sorted(manifest["objects"], key=lambda item: (control_rank(item), item.get("last_modified") or "", item["key"]))
    for item in ordered:
        old_identity = mapping_key(*reference_identity(item))
        journal = load_journal(s3, recovery_bucket, manifest, item) if resume else None
        if journal:
            digest, size = sha256_object(s3, buckets[item["layer"]], item["key"], journal["target_version_id"])
            if (digest, size) != (journal["restored_sha256"], journal["restored_size"]):
                raise ValueError(f"Restore journal does not match target: {item['key']}")
            mapping[old_identity] = journal
            continue
        content = None
        if control_rank(item):
            content = read_bytes(s3, recovery_bucket, item["archive_key"])
            content = rewrite_control(item, content, mapping, buckets)
            options = {"Bucket": buckets[item["layer"]], "Key": item["key"], "Body": content,
                       "ContentType": "application/json",
                       "Metadata": {"movemint-snapshot": manifest["snapshot_id"]}}
            if item["key"].endswith("/SUCCESS.json"):
                options["IfNoneMatch"] = "*"
            response = s3.put_object(**options)
            digest, size = hashlib.sha256(content).hexdigest(), len(content)
        else:
            with tempfile.TemporaryDirectory(prefix="movemint-restore-") as directory:
                path = Path(directory) / "object"
                s3.download_file(recovery_bucket, item["archive_key"], str(path))
                s3.upload_file(str(path), buckets[item["layer"]], item["key"], ExtraArgs={
                    "Metadata": {"movemint-snapshot": manifest["snapshot_id"]}})
            response = s3.head_object(Bucket=buckets[item["layer"]], Key=item["key"])
            digest, size = item["sha256"], item["size"]
        version = response.get("VersionId")
        if version in (None, "", "null"):
            raise ValueError("Restored buckets must have versioning enabled")
        journal = {"target_version_id": version, "restored_sha256": digest, "restored_size": size}
        s3.put_object(Bucket=recovery_bucket, Key=journal_key(manifest, item), Body=json_bytes(journal),
                      ContentType="application/json", ServerSideEncryption="AES256")
        mapping[old_identity] = journal
    result = verify_restore(s3, recovery_bucket, manifest, buckets, mapping)
    result["mapping"] = [{"layer": identity[0], "key": identity[2], "source_version_id": identity[3],
                          "target_version_id": value["target_version_id"]}
                         for identity, value in mapping.items()]
    s3.put_object(Bucket=recovery_bucket,
                  Key=f"restores/{manifest['environment']}/{manifest['snapshot_id']}/COMPLETE.json",
                  Body=json_bytes(result), ContentType="application/json", ServerSideEncryption="AES256")
    return result


def verify_restore(s3, recovery_bucket, manifest, buckets, mapping=None):
    if mapping is None:
        mapping = {}
        for item in manifest["objects"]:
            journal = load_journal(s3, recovery_bucket, manifest, item)
            if not journal:
                raise ValueError(f"Missing restore journal: {item['key']}")
            mapping[mapping_key(*reference_identity(item))] = journal
    verified = 0
    for item in sorted(manifest["objects"], key=lambda value: (control_rank(value), value["key"])):
        journal = mapping[mapping_key(*reference_identity(item))]
        digest, size = sha256_object(s3, buckets[item["layer"]], item["key"], journal["target_version_id"])
        if control_rank(item):
            expected = rewrite_control(item, read_bytes(s3, recovery_bucket, item["archive_key"]),
                                       mapping, buckets)
            expected_pair = (hashlib.sha256(expected).hexdigest(), len(expected))
        else:
            expected_pair = (item["sha256"], item["size"])
        if (digest, size) != expected_pair:
            raise ValueError(f"Restored object failed verification: {item['layer']}/{item['key']}")
        verified += 1
    return {"snapshot_id": manifest["snapshot_id"], "objects_verified": verified,
            "references_remapped": sum(1 for item in manifest["objects"] if control_rank(item))}


def foundation_outputs():
    return command_json("terraform", "-chdir=a2/infra/foundation", "output", "-json")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("backup", "verify-backup", "restore", "verify-restore"))
    parser.add_argument("--environment", choices=("dev", "prod"), required=True)
    parser.add_argument("--snapshot-id")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    if args.command != "backup" and not args.snapshot_id:
        parser.error("--snapshot-id is required for verification and restore")
    outputs = foundation_outputs()
    recovery_bucket, state_bucket = outputs["recovery_bucket"]["value"], outputs["state_bucket"]["value"]
    with environment_storage(args.environment) as storage:
        s3 = aws_client("s3")
        buckets = {"raw": storage.raw_bucket, "cleaned": storage.cleaned_bucket}
        if args.command == "backup":
            workflow = command_json("terraform", f"-chdir=a2/infra/envs/{args.environment}",
                                    "output", "-json", "workflow")
            manifest, version = create_backup(s3, args.environment, buckets, recovery_bucket, state_bucket, workflow)
            result = {"snapshot_id": manifest["snapshot_id"], "manifest_version_id": version,
                      "objects_verified": len(manifest["objects"]),
                      "bytes_verified": sum(item["size"] for item in manifest["objects"])}
        else:
            manifest = load_manifest(s3, recovery_bucket, args.environment, args.snapshot_id)
            if args.command == "verify-backup":
                result = verify_backup(s3, recovery_bucket, manifest)
            elif args.command == "restore":
                result = restore_snapshot(s3, recovery_bucket, manifest, buckets, args.resume)
            else:
                result = verify_restore(s3, recovery_bucket, manifest, buckets)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
