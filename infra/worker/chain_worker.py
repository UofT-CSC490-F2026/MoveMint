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

from .run_requests import accepted_dataset, accepted_inputs, create_once, prepare_gold, prepare_training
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


def requested_inputs(chain, dataset):
    """What the chain asks this stage to be built from, in comparable form."""
    stage = chain[dataset]
    if dataset == "gold":
        synthetic = stage.get("synthetic")
        return {"silver_runs": stage["silver_runs"], "previous_gold": stage["previous_gold"],
                "split_seed": stage["split_seed"], "n_test_participants": stage["n_test"], "synthetic": synthetic,
                "youtube_manifest": stage["youtube_manifest"]["sha256"] if synthetic is not None else None}
    return {"gold_run": chain["gold"]["run_id"], "recipe": stage["recipe"], "exercise_id": stage["exercise_id"],
            "baseline_run": stage["baseline_run"], "gate_tolerance": stage["gate_tolerance"],
            "youtube_manifest": stage["youtube_manifest"]["sha256"]}


def built_inputs(manifest, dataset):
    """What an accepted run was built from, in the same form as requested_inputs."""
    def run_id(reference):
        return reference and reference["run_id"]

    files = {entry["path"]: entry["sha256"] for entry in manifest.get("files", [])}
    if dataset == "gold":
        return {"silver_runs": [run_id(reference) for reference in manifest["silver_runs"]],
                "previous_gold": run_id(manifest.get("previous_gold")),
                "split_seed": manifest["split_seed"], "n_test_participants": manifest["n_test_participants"],
                "synthetic": manifest.get("synthetic"), "youtube_manifest": files.get("youtube_manifest.json")}
    return {"gold_run": run_id(manifest["gold_run"]), "recipe": manifest["recipe"],
            "exercise_id": manifest["exercise_id"], "baseline_run": run_id(manifest.get("baseline_run")),
            "gate_tolerance": manifest["gate_tolerance"], "youtube_manifest": files.get("youtube_manifest.json")}


def stage_request(s3, storage, chain, dataset):
    """The next workflow's request, or None when that run is already accepted with the chain's inputs."""
    stage = chain[dataset]
    found = accepted_dataset(s3, storage, stage["run_id"])
    if found == dataset:
        wanted, built = requested_inputs(chain, dataset), built_inputs(accepted_inputs(s3, storage, stage["run_id"]), dataset)
        differ = sorted(name for name in wanted if wanted[name] != built[name])
        if differ:
            raise ValueError(f"{stage['run_id']} is accepted but was built with other {', '.join(differ)}; "
                             "use a new --name")
        return None
    if found is not None:
        raise ValueError(f"{stage['run_id']} is an accepted {found} run, not {dataset}")
    with tempfile.TemporaryDirectory(prefix="movemint-chain-") as directory:
        manifest = Path(directory) / "youtube_manifest.json"
        entry = stage.get("youtube_manifest")
        if entry is not None:
            download_pinned(s3, *split_uri(entry["uri"]), entry, manifest)
        if dataset == "gold":
            synthetic = stage.get("synthetic")
            return prepare_gold(s3, storage, stage["run_id"], stage["silver_runs"], stage["previous_gold"],
                                stage["split_seed"], stage["n_test"], synthetic=synthetic,
                                youtube_manifest=manifest if synthetic is not None else None)
        return prepare_training(s3, storage, stage["run_id"], chain["gold"]["run_id"], stage["recipe"],
                                baseline_run_id=stage["baseline_run"], exercise_id=stage["exercise_id"],
                                youtube_manifest=manifest, gate_tolerance=stage["gate_tolerance"])


def write_reference(s3, bucket, key, reference, run_id):
    """Write the stage reference once; a rerun may only turn this run's pending request into accepted."""
    body = json_bytes(reference)
    try:
        return create_once(s3, bucket, key, body, ContentType="application/json")
    except ValueError:
        existing, _ = get_json(s3, bucket, key)
        pending = existing.get("accepted") is False and (existing.get("request") or {}).get("run_id") == run_id
        if not (reference["accepted"] and pending):
            raise
    return s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/json")["VersionId"]


def run(s3, storage, step, uri, version, sha256):
    chain = load_chain(s3, storage.raw_bucket, uri, version, sha256)
    dataset = STAGES[step]
    request = stage_request(s3, storage, chain, dataset)
    reference = {"accepted": request is None, "request": request}
    write_reference(s3, storage.raw_bucket, chain_key(chain["chain_id"], f"requests/{dataset}.json"),
                    reference, chain[dataset]["run_id"])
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
