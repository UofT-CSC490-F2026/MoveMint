"""Create and hash-verify an independent snapshot of current dev S3 objects."""

from datetime import datetime, timezone
import hashlib
import json
from uuid import uuid4

import pyarrow.fs as fs

from a2.pipelines.shared.dataset_mapper import resolve_filesystem
from .s3_runtime import command_json, development_storage


def main():
    recovery = command_json("terraform", "-chdir=a2/infra/foundation", "output", "-json", "recovery_bucket")
    snapshot_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    uri = f"s3://{recovery}/snapshots/dev/{snapshot_id}"
    # A completed manifest is written only after every copy passes SHA-256 checks.
    with development_storage() as storage:
        target_fs, target = resolve_filesystem(uri)
        manifest = {"snapshot_id": snapshot_id, "environment": "dev", "scope": "current objects only; not historical versions", "objects": []}
        for layer, bucket in (("raw", storage.raw_bucket), ("cleaned", storage.cleaned_bucket)):
            source_fs, root = resolve_filesystem(f"s3://{bucket}")
            for info in source_fs.get_file_info(fs.FileSelector(root, recursive=True)):
                if info.type != fs.FileType.File:
                    continue
                relative = info.path[len(root.rstrip("/")) + 1:]
                destination = f"{target}/{layer}/{relative}"
                fs.copy_files(info.path, destination, source_filesystem=source_fs, destination_filesystem=target_fs)
                with source_fs.open_input_stream(info.path) as stream:
                    expected = hashlib.file_digest(stream, "sha256").hexdigest()
                with target_fs.open_input_stream(destination) as stream:
                    actual = hashlib.file_digest(stream, "sha256").hexdigest()
                if actual != expected:
                    raise ValueError(f"Backup verification failed: {layer}/{relative}")
                manifest["objects"].append({"source_bucket": bucket, "key": relative, "layer": layer,
                                            "size": info.size, "sha256": actual})
                if len(manifest["objects"]) % 100 == 0:
                    print(f"Verified {len(manifest['objects'])} backup objects", flush=True)
        with target_fs.open_output_stream(f"{target}/manifest.json") as stream:
            stream.write(json.dumps(manifest, indent=2).encode())
    print(json.dumps({"snapshot_uri": uri, "objects_verified": len(manifest["objects"]),
                      "bytes_verified": sum(item["size"] for item in manifest["objects"])}, indent=2))


if __name__ == "__main__":
    main()
