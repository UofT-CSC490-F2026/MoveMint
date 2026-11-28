"""Cloud chain task: write the gold or training request once the stage before it is accepted.

The chain request (uploads/<chain_id>/request.json, version-pinned) names every run. Each
prepare step writes uploads/<chain_id>/requests/<stage>.json, which the chain state machine
reads to start the next workflow; an already accepted run is marked and skipped.
"""

import argparse
import hashlib
import logging
import os
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace

from .run_requests import accepted_dataset, create_once, prepare_gold, prepare_training
from .workflow_worker import INVALID_INPUT_EXIT, aws_client, download_pinned, get_json, json_bytes, split_uri


CHAIN_ID = re.compile(r"chain-[A-Za-z0-9][A-Za-z0-9_-]{0,57}")
STAGES = {"prepare-gold": "gold", "prepare-training": "training"}


def chain_key(chain_id, name="request.json"):
    return f"uploads/{chain_id}/{name}"


def load_chain(s3, raw_bucket, uri, version, sha256):
    """The pinned chain request, checked for identity, hash and shape."""
    bucket, key = split_uri(uri)
    chain_id = key.split("/")[1] if key.count("/") == 2 else ""
    if bucket != raw_bucket or not CHAIN_ID.fullmatch(chain_id) or key != chain_key(chain_id):
        raise ValueError("The chain request must be uploads/chain-<name>/request.json in this environment")
    chain, content = get_json(s3, bucket, key, version)
    if hashlib.sha256(content).hexdigest() != sha256:
        raise ValueError("Chain request SHA-256 mismatch")
    if chain.get("schema_version") != 1 or chain.get("chain_id") != chain_id or not {"gold", "training"} <= set(chain):
        raise ValueError("Chain request identity or shape is invalid")
    return chain


def stage_request(s3, storage, chain, dataset):
    """The next workflow's request, or None when that run is already accepted."""
    stage = chain[dataset]
    found = accepted_dataset(s3, storage, stage["run_id"])
    if found == dataset:
        return None
    if found is not None:
        raise ValueError(f"{stage['run_id']} is an accepted {found} run, not {dataset}")
    if dataset == "gold":
        return prepare_gold(s3, storage, stage["run_id"], stage["silver_runs"], stage["previous_gold"],
                            stage["split_seed"], stage["n_test"])
    with tempfile.TemporaryDirectory(prefix="movemint-chain-") as directory:
        manifest = Path(directory) / "youtube_manifest.json"
        entry = stage["youtube_manifest"]
        download_pinned(s3, *split_uri(entry["uri"]), entry, manifest)
        return prepare_training(s3, storage, stage["run_id"], chain["gold"]["run_id"], stage["recipe"],
                                baseline_run_id=stage["baseline_run"], exercise_id=stage["exercise_id"],
                                youtube_manifest=manifest, gate_tolerance=stage["gate_tolerance"])


def run(s3, storage, step, uri, version, sha256):
    chain = load_chain(s3, storage.raw_bucket, uri, version, sha256)
    dataset = STAGES[step]
    request = stage_request(s3, storage, chain, dataset)
    reference = {"accepted": request is None, "request": request}
    create_once(s3, storage.raw_bucket, chain_key(chain["chain_id"], f"requests/{dataset}.json"),
                json_bytes(reference), ContentType="application/json")
    logging.info("%s: %s", step, "already accepted" if request is None else request["manifest_uri"])
    return reference


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=sorted(STAGES))
    parser.add_argument("--chain-uri", required=True)
    parser.add_argument("--chain-version", required=True)
    parser.add_argument("--chain-sha256", required=True)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    storage = SimpleNamespace(raw_bucket=os.environ["RAW_BUCKET"], cleaned_bucket=os.environ["CLEANED_BUCKET"])
    s3 = aws_client("s3")
    try:
        run(s3, storage, args.step, args.chain_uri, args.chain_version, args.chain_sha256)
    except ValueError as error:
        logging.error("%s rejected invalid input: %s", args.step, error)
        raise SystemExit(INVALID_INPUT_EXIT) from error


if __name__ == "__main__":
    main()
