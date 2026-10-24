"""Empty versioned environment buckets after verifying a named recovery snapshot."""

import argparse
import json

from .recovery import foundation_outputs, load_manifest, verify_backup
from .s3_runtime import command_json, environment_storage
from .workflow_worker import aws_client


def running_executions(stepfunctions, state_machine_arn):
    if not state_machine_arn:
        return []
    paginator = stepfunctions.get_paginator("list_executions")
    return list(paginator.paginate(stateMachineArn=state_machine_arn, statusFilter="RUNNING")
                .search("executions[].executionArn"))


def empty_versioned_bucket(s3, bucket):
    deleted = 0
    while True:
        batch = []
        paginator = s3.get_paginator("list_object_versions")
        for page in paginator.paginate(Bucket=bucket):
            for item in page.get("Versions", []):
                batch.append({"Key": item["Key"], "VersionId": item["VersionId"]})
            for item in page.get("DeleteMarkers", []):
                batch.append({"Key": item["Key"], "VersionId": item["VersionId"]})
            while len(batch) >= 1000:
                response = s3.delete_objects(Bucket=bucket, Delete={"Objects": batch[:1000], "Quiet": True})
                if response.get("Errors"):
                    raise ValueError(f"S3 deletion failed: {response['Errors']}")
                deleted += 1000
                batch = batch[1000:]
        if batch:
            response = s3.delete_objects(Bucket=bucket, Delete={"Objects": batch, "Quiet": True})
            if response.get("Errors"):
                raise ValueError(f"S3 deletion failed: {response['Errors']}")
            deleted += len(batch)
        check = next(iter(s3.get_paginator("list_object_versions").paginate(
            Bucket=bucket, PaginationConfig={"MaxItems": 1})))
        if not check.get("Versions") and not check.get("DeleteMarkers"):
            return deleted


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=("dev", "prod"), required=True)
    parser.add_argument("--snapshot-id", required=True)
    parser.add_argument("--confirm", required=True,
                        help="Exact text: DELETE <environment> <snapshot-id>")
    args = parser.parse_args(argv)
    expected = f"DELETE {args.environment} {args.snapshot_id}"
    if args.confirm != expected:
        parser.error(f"--confirm must exactly equal: {expected}")

    foundation = foundation_outputs()
    recovery_bucket = foundation["recovery_bucket"]["value"]
    with environment_storage(args.environment) as storage:
        s3 = aws_client("s3")
        buckets = {"raw": storage.raw_bucket, "cleaned": storage.cleaned_bucket}
        manifest = load_manifest(s3, recovery_bucket, args.environment, args.snapshot_id)
        if manifest["source_buckets"] != buckets:
            raise ValueError("Snapshot does not belong to the selected environment buckets")
        backup = verify_backup(s3, recovery_bucket, manifest)
        workflow = command_json("terraform", f"-chdir=a2/infra/envs/{args.environment}",
                                "output", "-json", "workflow")
        active = running_executions(aws_client("stepfunctions"), workflow.get("state_machine_arn"))
        if active:
            raise ValueError(f"Refusing deletion while {len(active)} workflow execution(s) are running")
        deleted = {layer: empty_versioned_bucket(s3, bucket) for layer, bucket in buckets.items()}
        print(json.dumps({"environment": args.environment, "snapshot": backup,
                          "deleted_versions_and_markers": deleted}, indent=2))


if __name__ == "__main__":
    main()
