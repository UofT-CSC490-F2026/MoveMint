"""Download checksum-verified canonical tables from an accepted silver run."""

import argparse
import hashlib
import json
from pathlib import Path

import pyarrow.parquet as pq

from .s3_runtime import environment_storage
from infra.worker.run_requests import success_reference
from infra.worker.workflow_worker import SILVER_DATASETS, aws_client, download_pinned, output_tables, read_success, split_uri


def download(s3, storage, run_id, output):
    reference, dataset = success_reference(s3, storage.cleaned_bucket, run_id)
    if dataset not in SILVER_DATASETS:
        raise ValueError("Expected an accepted silver run")
    record = read_success(s3, reference, storage.cleaned_bucket)
    folder, _ = output_tables(dataset)
    output = Path(output)
    provenance = {"accepted_silver": reference, "record": record}
    source_path = output / "source.json"
    if source_path.exists() and json.loads(source_path.read_text()) != provenance:
        raise ValueError("Output belongs to another source snapshot")
    for name, entry in record["outputs"].items():
        target = output / folder / f"{name}.parquet"
        if target.exists():
            with target.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
                    raise ValueError(f"Cached source checksum mismatch: {target}")
        else:
            download_pinned(s3, *split_uri(entry["uri"]), entry, target)
    # Accepted inputs were validated by the cloud verifier; matching every byte
    # is sufficient here and avoids materializing all nested landmarks again.
    rows = {name: pq.read_metadata(output / folder / f"{name}.parquet").num_rows for name in record["outputs"]}
    source_path.write_text(json.dumps(provenance, indent=2) + "\n")
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--environment", choices=("dev", "prod"), default="dev")
    args = parser.parse_args(argv)
    with environment_storage(args.environment) as storage:
        print(json.dumps(download(aws_client("s3"), storage, args.run_id, args.output), indent=2))


if __name__ == "__main__":
    main()
