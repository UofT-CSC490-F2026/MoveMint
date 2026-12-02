# MoveMint infrastructure

Terraform and release scripts for MoveMint on AWS (`us-east-2`), in two parts:

- **Data platform** (dev and prod): raw and cleaned exercise-pose data in S3, and every data
  pipeline on Fargate through Step Functions workflows that process, independently verify, and then
  publish each run: UI-PRMD, KINECAL, YouTube and REHAB24 bronze → silver, silver → gold and exercise
  gold, webcam sessions → session gold, and model training with its evaluation gate. A parent state
  machine chains silver → gold → training in one execution.
- **Web app** (prod, `modules/app`): CloudFront, the built frontend in S3, the API container on EC2,
  RDS PostgreSQL, Cognito email-code sign-in and SES. Releases are in
  [DEPLOYMENT.md](DEPLOYMENT.md#5-the-demo-web-app-prod-only).

| Document | Contents |
|---|---|
| This README | Architecture, layout, environments, design decisions, quickstart, and tests |
| [DEPLOYMENT.md](DEPLOYMENT.md) | Bootstrap, remote state, image releases, the web app, CI, teardown/restore, backups |
| [WORKFLOW.md](WORKFLOW.md) | Preparing inputs, starting runs, the cloud chain, new exercises, REHAB24, attempts and success records |
| [modules/workflow/IAM.md](modules/workflow/IAM.md) | Why each workflow permission exists |
| [evidence/](evidence/README.md) | Dated deployment and verification records |

## Architecture

Data platform (one workflow; the web app's layout is in [DEPLOYMENT.md](DEPLOYMENT.md#5-the-demo-web-app-prod-only)):

```mermaid
flowchart LR
  dev[Developer laptop] -- "prepare: versioned sources + request.json" --> raw[(S3 raw)]
  dev -- "start run" --> sfn[Step Functions workflow]
  sfn --> process[Fargate: process] --> verify[Fargate: verify] --> record[Fargate: record]
  process -- read --> raw
  process -- "tables + processed.json" --> cleaned[(S3 cleaned)]
  verify -- "verified.json" --> cleaned
  record -- "SUCCESS.json (first writer wins)" --> cleaned
  ecr[(ECR: pinned images)] --> process & verify & record
  sfn -- "failed / timed out / aborted" --> sns[SNS email alerts]
```

Each run uploads a complete, version-pinned input manifest. The workflow runs
three separate Fargate tasks, each with its own IAM role that can write only that
stage's objects. Only verified outputs can be published, and consumers read the
accepted outputs from `SUCCESS.json`. See [WORKFLOW.md](WORKFLOW.md).

The same module is instantiated five times per environment: the silver workflow
above, plus `movemint-<env>-gold`, `-frontend`, `-training` and `-exercise_gold`. Each may
write only its own runs (`gold-*`, `frontend-*`, `train-*`, `exercise-gold-*`).
`movemint-<env>-chain` (`modules/chain`) starts silver, gold and training in order. Gold and training requests pin
earlier runs' `SUCCESS.json` versions instead of uploading data again. See the
[workflow table](WORKFLOW.md).

## Layout

```text
infra/
  foundation/          # Shared, never-destroyed stack: Terraform state, recovery
                       # snapshots, immutable image repository, account budget
  envs/dev/            # Dev environment: storage + network + compute + workflow
  envs/prod/           # Prod environment: same modules, separate state and resources,
                       # plus the web app (module "app") and the CI plan role (ci.tf)
  modules/
    foundation/        # Versioned state/recovery buckets, backup vault, immutable ECR, budget
    storage/           # Raw and cleaned buckets: private, encrypted, versioned, lifecycle rules
    network/           # VPC, two task subnets, HTTPS-only egress, S3 gateway endpoint, ECS cluster
    workflow/          # Stage tasks and roles, Step Functions, failure alerts
    chain/             # Parent state machine: silver → gold → training in one execution
    alerts/            # Failure emails for a state machine
    backup/            # Daily AWS Backup plan for an environment's buckets
    app/               # Prod demo web app: CloudFront, S3 site, EC2 API host, RDS, Cognito, SES
  containers/          # Dockerfile for the workflow image; api/ for the web app's API image and host scripts
  worker/              # Code inside the Fargate tasks: one worker per dataset (packaged in the image)
  scripts/             # Operator CLIs: publish an image, prepare/start/inspect runs, repair restored records
  tests/               # Python tests for the scripts, workers and Lambdas (no AWS needed)
  evidence/            # Dated deployment and verification records
```

Every module has `variables.tf`, `outputs.tf`, `versions.tf`, and a `tests/` folder of
`terraform test` checks. Resources are in `main.tf`, or split by concern in `modules/app`
(`auth.tf`, `database.tf`, `host.tf`, `network.tf`, `web.tf`, `backup.tf`).

## Design decisions

| Decision | Why |
|---|---|
| Dev and prod call the same modules; only a `locals` block differs | Prod runs the code dev tested; a change is reviewed once |
| Prod pins the exact image digest tested in dev, from an immutable ECR repository | A release can't change between test and deploy |
| Every run is a version-pinned manifest: process → independent verify → write-once `SUCCESS.json` | Reproducible runs; consumers only read accepted, verified outputs |
| One IAM role per stage, each writing only its own objects; no delete permission | A faulty stage can't rewrite another stage's output or remove data |
| A parent Step Functions chain rather than EventBridge rules | Choosing the next run's inputs needs state; one execution per chain with retries and history |
| Models are promoted into git (`workflow promote`), and the API image bakes them in | No model-serving infrastructure; every release says exactly which model it serves, checked by SHA-256 in CI |
| Web app on one EC2 container behind CloudFront (VPC origin), RDS in private subnets | Lambda's adapter buffers responses, so cues would arrive at the end of a set, not per rep; one uvicorn worker keeps live-coaching state in memory; about $37/month |
| Only prod runs the web app full time | Cost; dev gets the same module on demand (next steps below) |
| Python scripts only where Terraform doesn't apply (runs, image builds, restores) | Runs are data operations, not infrastructure state ([below](#why-there-are-python-scripts)) |

Pipeline-specific decisions and the first cloud results: [docs/cloud-pipeline-decisions.md](../docs/cloud-pipeline-decisions.md),
[docs/cloud-training-results.md](../docs/cloud-training-results.md).

## Environments

Dev and prod call the same modules. Each root's `main.tf` starts with a `locals`
block holding the only settings that differ:

| Setting | Dev | Prod |
|---|---|---|
| VPC CIDR | `10.40.0.0/16` | `10.41.0.0/16` |
| Log retention | 14 days | 30 days |
| Backup retention | 14 days | 35 days |
| Terraform state key | `environments/dev/terraform.tfstate` | `environments/prod/terraform.tfstate` |

Both use `us-east-2`, where the foundation's image repository lives. Bucket names
got a random suffix when first created (`movemint-dev-raw-…`) and are now pinned in
each root's `recovery.auto.tfvars.json`, so a recreated environment keeps the same
`s3://` URIs. Scripts still read names from Terraform outputs. For what is currently deployed, see [evidence/](evidence/README.md).

**Web app release path.** The web app (`modules/app`) is a reusable module like the others. To keep the
demo's cost down (~$37/month), only prod runs it full time. The release is tested before it reaches prod:

- every PR runs the backend and frontend suites and Playwright e2e of every user flow against a real API
  and Postgres;
- Release check builds and smoke-tests the exact API image, which prod then pins by digest;
- the released models are checked against their SHA-256 and example scores
  (`form-analysis-model/tests/test_released_models.py`).

Next steps, as usage grows:

1. **`module "app"` in dev, on demand**: created for a release or a drill, then destroyed, so dev mirrors
   prod without paying for a second app full time.
2. **Promote one digest image → dev → cloud e2e → prod**, with a short canary in an e2e clinic. This adds a
   write OIDC role per environment and, while SES is in its sandbox, a verified test inbox for sign-in codes.
3. **Camera rep counting in e2e**, once a recorded video of a person is available for the fake webcam.
   Counting is covered today by the pipeline tests with [synthetic sessions](../docs/synthetic-app-data.md).
4. **Restore drill on the on-demand dev app** (step 1): teardown → restore → relink → verify
   ([steps](DEPLOYMENT.md#teardown-and-restore)), recorded in [evidence/](evidence/README.md).

## Quickstart (existing deployment)

From the repository root, signed in to AWS (`aws login`). On Windows use
`.venv/Scripts/python.exe`; on macOS/Linux use `.venv/bin/python`.

```sh
aws sts get-caller-identity                                       # confirm the account
terraform -chdir=infra/envs/dev init "-backend-config=backend.hcl"
terraform -chdir=infra/envs/dev plan -out=dev.tfplan           # review before applying
terraform -chdir=infra/envs/dev apply dev.tfplan

python -m infra.scripts.workflow prepare clinical --run-id clinical-001 --request-file infra/.requests/clinical.json
python -m infra.scripts.workflow start --request-file infra/.requests/clinical.json --wait
```

A successful run ends with `SUCCEEDED` and prints the URI of its `SUCCESS.json`.
Setting up from nothing (foundation, state, first image) is in
[DEPLOYMENT.md](DEPLOYMENT.md), and so is the prod demo web app (release, redeploy, teardown).

## Security settings

Data buckets (`modules/storage`):

- All four S3 Block Public Access settings; no public or cross-account grants.
- Bucket-owner-enforced ownership (ACLs disabled) and default SSE-S3 encryption.
- Versioning, plus a bucket policy denying non-HTTPS requests. AWS service
  principals are excluded from that deny, as AWS recommends; the policy grants them nothing.
- The cleaned bucket refuses any `SUCCESS.json` write without `If-None-Match: *`,
  so a success record can be created once and never overwritten.
- `force_destroy = false`: Terraform refuses to delete buckets that hold data.

Compute (`modules/workflow`, `modules/network`):

- Containers run as UID 10001 with a read-only root filesystem and all Linux
  capabilities dropped. Images are pinned by digest from an immutable repository.
- Tasks have no inbound rules and outbound HTTPS only; S3 traffic uses a gateway endpoint.
- Each stage's role can write only its own objects and none can delete; see
  [IAM.md](modules/workflow/IAM.md). Signed-in users get no permissions from this
  code; their own IAM permissions decide what they can access.

## Alerts, budget, and task sizing

- **Failure alerts:** each environment's workflow emails `alert_emails` through
  SNS when an execution fails, times out, or is aborted. Each address must click
  AWS's confirmation email once.
- **Budget:** the foundation creates one account-wide monthly budget (default
  25 USD) when `budget_emails` is set, emailing at 80% of actual spend and when
  forecast spend exceeds the limit. Dev and prod share the account, so it covers both.
- **Task sizing:** the workflow module's `task_cpu`, `task_memory_mib`,
  `ephemeral_storage_gib`, `stage_timeout_seconds`, and `execution_timeout_seconds`
  default to the tested values (1 vCPU, 4 GiB, 20/20/10-minute stages, 2-hour
  executions). Raise them in an environment's module call for larger inputs.

Pass addresses at plan time instead of committing personal emails:

```sh
export TF_VAR_alert_emails='["you@example.com"]'     # bash; envs/dev or envs/prod
$env:TF_VAR_alert_emails = '["you@example.com"]'     # PowerShell
# Use TF_VAR_budget_emails the same way for the foundation.
```

## Storage costs and lifecycle

S3 bills for stored data, requests, and transfer, and every object version counts.
Lifecycle rules abort unfinished multipart uploads after 7 days in both buckets
and remove overwritten or deleted cleaned-bucket versions after 90 days. Raw
versions are never expired because run manifests pin them. Current objects,
including failed attempts' outputs, are never deleted automatically.

## Tests

Neither needs AWS credentials:

```sh
python -m data_pipeline.youtube_pose --download-model   # once: two workflow tests run the real pose model
python -m pytest infra/tests -q      # scripts, workers and Lambdas

# Terraform modules, against a mocked AWS provider (creates nothing)
for module in storage network workflow chain alerts backup foundation app; do
  terraform -chdir=infra/modules/$module init -input=false
  terraform -chdir=infra/modules/$module test
done
```

The module tests check bucket security and lifecycle settings, HTTPS-only egress,
immutable images, each stage's exact IAM write paths, alerts, the budget, the web app's
settings, and variable validation. CI runs both on every PR (`.github/workflows/terraform.yml`,
`tests.yml` and `coverage.yml`). Also run `terraform fmt -check -recursive infra` and
`terraform validate` in each root before opening a pull request.

## Why there are Python scripts

Every AWS resource is defined in Terraform, in modules shared by dev and prod.
Python appears only where Terraform does not apply:

| Code | Why it is not Terraform |
|---|---|
| `worker/` | The pipeline workload itself: process, verify and record for each dataset (silver, gold, exercise gold, frontend, training) and the chain's prepare steps. Terraform deploys it as a digest-pinned container image. |
| `scripts/publish_api_image.py`, `deploy_api.py`, `deploy_frontend.py`, `build_cognito_sender.py` | Web app releases: build and smoke-test the API image, roll it onto the host with live checks, and upload the frontend with rollback. Terraform pins only the tested digest. |
| `scripts/demo_users.py` | Demo accounts and the Cognito export/relink used by teardown and restore. These are app data, not infrastructure. |
| `scripts/chain.py`, `exercise_data.py`, `exercise_run.py`, `rehab24_run.py` | Prepare and start the cloud chain and the new-exercise and REHAB24 runs. |
| `scripts/workflow.py` | Uploads one run's inputs and starts or inspects an execution. Runs are data operations, not infrastructure state: as Terraform resources, every run would live in state and `destroy` would delete data. |
| `scripts/publish_image.py` | Builds the image, smoke-tests real inference, pushes it, and pins the digest in tfvars. Building artifacts is a release step, so Terraform deploys only an immutable image that already passed its checks. |
| `scripts/restore.py` | After an AWS Backup restore, rewrites run manifests and success records to the restored objects' new version IDs and bucket names, then verifies every accepted run. Rewriting object contents is a one-off data repair, and Terraform has no restore-job resource. |
| `scripts/s3_runtime.py` | Shared helper for the CLIs: reads Terraform outputs and lends them temporary AWS CLI credentials. |
| `scripts/run_monitor.py` | Shared by `exercise_run` and `rehab24_run`: starts a run once (or attaches to the running one) and waits for its accepted `SUCCESS.json`, renewing expired credentials. Watching runs is a laptop-side operation, not infrastructure. |

Backups are a Terraform module (`modules/backup`), not a script; `restore.py` only
repairs records after a restore. State-backend
setup is two committed `backend.hcl` files.

To re-verify an accepted silver run's tables against the original local sources:

```sh
python -m infra.worker.verify_pipeline_s3 clinical --raw s3://RAW-BUCKET/uploads/RUN/sources --cleaned s3://CLEANED-BUCKET/runs/RUN/attempts/ATTEMPT --local-source data/sample-raw-data/UI-PRMD/Segmented
python -m infra.worker.verify_pipeline_s3 youtube --raw s3://RAW-BUCKET/uploads/RUN/sources --cleaned s3://CLEANED-BUCKET/runs/RUN/attempts/ATTEMPT --local-source data/sample-raw-data/youtube --manifest data_pipeline/manifests/youtube.json
```

Use the accepted attempt from the run's `SUCCESS.json`. Verification checks data
integrity (hashes, schemas, exact recomputation); label quality is handled upstream
(UI-PRMD's scale is checked from bone lengths, YouTube labels are reviewed in the manifest).

## References

- [S3 security best practices](https://docs.aws.amazon.com/AmazonS3/latest/userguide/security-best-practices.html)
- [S3 policy condition keys](https://docs.aws.amazon.com/AmazonS3/latest/userguide/amazon-s3-policy-keys.html)
- [S3 pricing](https://aws.amazon.com/s3/pricing/)
