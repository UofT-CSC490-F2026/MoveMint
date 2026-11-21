# Workflow permissions

`iam-worker-baseline.json` was generated with IAM Policy Autopilot 0.3.0 against
the boto3 worker source, with the environment's region, account, and Terraform
directory supplied. From the repository root (substitute your absolute path):

```powershell
uvx iam-policy-autopilot@latest generate-policies C:/path/to/MoveMint/a2/infra/worker/workflow_worker.py --tf-dir C:/path/to/MoveMint/a2/infra/envs/dev --region us-east-2 --account 755610386764 --service-hints s3 --pretty
```

The generated baseline is intentionally broader than the deployed roles and is
kept as evidence of what the worker's boto3 calls can need; Terraform does not
read it. `iam.tf` lists the deployed actions explicitly (GetObject,
GetObjectVersion, and PutObject), scoped to this environment's upload/run
prefixes, and `tests/workflow.tftest.hcl` asserts them. SSE-S3 and
bucket-owner-enforced ownership require none of the generated KMS, ACL, tagging,
object-lock, or access-point permissions. Arrow's native S3 implementation is
outside the Python analyzer: listing and bucket-location permissions are explicit
additions for process and verify, and multipart permissions for process only.
The shared Parquet writer skips S3 directory creation, avoiding ancestor marker
writes outside the permitted attempt prefix; S3 objects need no directory setup.

Each stage can create only its own objects inside an attempt. Process can write
the dataset tables, `inference_pose_frames.parquet`, and `processed.json`.
Verify can write only `verified.json`, so it cannot rewrite the tables it checks,
and process cannot write its own verification. Record can write only
`runs/*/SUCCESS.json`; it cannot change the tables or verification reports.
The cleaned bucket denies success-record writes without `If-None-Match: *`.
Worker roles have no delete permission. Version IDs and SHA-256 values in each
success record identify the accepted objects even if a privileged user later
writes newer versions.

The gold, frontend and training instances of this module each set `datasets` to
their one dataset and `run_prefix` to `gold-`, `frontend-` or `train-`. Each keeps the
same per-stage split inside its own runs. For example, training's process role writes
only `runs/train-*/attempts/*/training/*` and `processed.json`, verify only
`verified.json`, and record only `runs/train-*/SUCCESS.json`. So no workflow can write
another's runs.

These instances read earlier runs' success records and outputs through the same read
grant. They work on staged local copies with plain boto3 `GetObject`/`PutObject`, so
their roles get no listing, bucket-location or multipart permissions.

The orchestration role can run only the three pinned task definitions in its
cluster, pass only their execution/task roles to ECS, and describe/stop tasks in
that cluster. The ECS `.sync` integration uses the documented
`StepFunctionsGetEventsForECSTaskRule`. ECR authorization and CloudWatch log
delivery management APIs require wildcard resources; data access does not.
The separate execution role can pull only the foundation repository and write
worker logs. Trust policies bind AWS services to this account and appropriate
source ARNs.

References: [ECS integration permissions](https://docs.aws.amazon.com/step-functions/latest/dg/connect-ecs.html),
[S3 conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html).
