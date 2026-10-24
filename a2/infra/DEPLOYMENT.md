# Data platform deployment

Steps 1–2 established the foundation and clinical compute described below.
Step 3 adds the [manual clinical/YouTube workflow](WORKFLOW.md), with verification
and conditional publication on AWS. Web applications, databases, gold processing,
and training remain outside this deployment.

## Step 3 verified deployment

The manual workflow is deployed in dev (`us-east-2`). Both clinical and YouTube
executions completed processing, verification, and conditional publication, with
all six tasks exiting zero. The accepted table/report versions were independently
read back and SHA-256 checked. No tasks remained running. An invalid manifest
failed after exactly two distinct UUID attempts and produced no success record
before the valid rerun. All 84 relevant regression tests passed; native CPU
inference and non-root scratch checks passed in the published container.

Dev's final Terraform plan has no changes. All three roots validate. Prod pins
the same tested image; its preview adds 46 resources with no changes/deletions,
and it has not been applied. See [workflow commands](WORKFLOW.md) and
[machine-readable evidence](evidence/step3.json).

The YouTube smoke run used a separate manifest containing the three cached
videos/four clips. The full curated manifest was preserved; its other two videos
must be cached before preparing a complete run from that manifest.

## Steps 1–2 deployment evidence (October 23, 2026)

Dev foundation and clinical compute are deployed in `us-east-2`; the original raw
and cleaned buckets were preserved. Dev re-plans with no changes. Prod has its own
backend and the same image digest, and its final preview adds 30 resources without
changes or deletions; prod has not been applied.

The Fargate run `clinical-20261023T232155Z-2496c53a` exited with code zero and passed
source SHA-256 checks, canonical schema/metadata validation, and exact equality
with independently mapped local inputs: 400 source files (24,174,166 bytes),
200 recordings, 18,808 pose frames, and 200 repetition annotations for 10 participants.
No tasks remained running after verification. All 71 non-gold pipeline and
infrastructure regression tests passed; all three Terraform roots validated.

An independent snapshot of the pre-run dev data verified 413 objects
(100,034,289 bytes). This is a completed copy verification, not a tested restore.
See [machine-readable deployment evidence](evidence/step1-2.json) for the task,
image, S3 locations, snapshot, and backend details.

## Module and environment boundaries

```text
infra/foundation/        # independent state, recovery, and release artifacts
infra/envs/dev/          # storage + network + clinical_compute + workflow
infra/envs/prod/         # same module sources, separate state and resources
infra/modules/
  foundation/           # versioned state/recovery buckets and immutable ECR tags
  storage/              # existing raw/cleaned buckets; resource addresses preserved
  network/              # two task subnets, HTTPS egress, S3 gateway endpoint
  clinical_compute/     # ECS cluster, one-off task definition, roles, and logs
  workflow/             # clinical/YouTube stages, Step Functions, publication roles
```

Both environment roots default to `us-east-2`, matching the deployed dev buckets.
Prod had no deployed buckets when this was configured. Dev and prod use distinct
CIDRs (`10.40.0.0/16`, `10.41.0.0/16`) and log retention (14 and 30 days).
No production resources are deployed by setting up its backend or running a plan.

The foundation is outside both environments. Its buckets and repository refuse
Terraform destruction and have `force_destroy`/`force_delete` disabled. This is
protection against an environment deletion, not against account loss or malicious
administrators. Keep foundation out of the production recovery rehearsal.

## Bootstrap and remote state

Run from the repository root with Terraform >= 1.10, AWS CLI v2, and an authenticated
AWS identity. Use the project virtual environment for Python commands.

For a **new foundation only**:

```powershell
aws sts get-caller-identity
terraform -chdir=a2/infra/foundation init
terraform -chdir=a2/infra/foundation plan "-out=foundation.tfplan"
terraform -chdir=a2/infra/foundation apply foundation.tfplan
python -m a2.infra.scripts.configure_backend dev
python -m a2.infra.scripts.configure_backend prod
```

The configuration script uses the foundation outputs to write each environment's
`backend.hcl` and `backend.tf`. Dev and prod have different state keys in the same
encrypted, versioned state bucket, with S3-native locking (`use_lockfile = true`).
The backend also restricts the permitted AWS account. Existing local state is
copied to a versioned safety key before migration. The script refuses to overwrite
an existing remote state when an unrelated local state is present.

For an **existing deployment on a fresh checkout**, use the committed backend
configuration directly; do not create another foundation:

```powershell
terraform -chdir=a2/infra/envs/dev init "-backend-config=backend.hcl"
terraform -chdir=a2/infra/envs/prod init "-backend-config=backend.hcl"
```

The bootstrap foundation deliberately uses local state to avoid requiring a state
bucket before it can create one. `configure_backend` copies that state to
`bootstrap/foundation.tfstate` in the versioned state bucket. Repeat this copy after
future foundation changes. Recover that file before managing an existing foundation
from a fresh checkout; otherwise Terraform would attempt to create a second stack.
Local migration safety files and bootstrap state remain Git-ignored; OneDrive
exclusions are separate from Git exclusions.

## Build and publish the clinical release

Docker Desktop must already be running with its Linux engine enabled.

```powershell
python -m a2.infra.scripts.publish_clinical
```

This builds an AMD64 image from a digest-pinned Python base, installing only the
clinical dependency, pinned PyArrow. The build context excludes datasets, AWS
configuration, Terraform state, and secrets. The image runs as UID 10001.
ECR authentication uses a short-lived token in an isolated temporary Docker config,
removed on success or failure; the user's normal Docker configuration is unchanged.
The publisher pushes a unique immutable tag and writes the digest to
`envs/dev/release.auto.tfvars`. Commit that non-secret release input with the code.

Before the first release, `container_image = null` allows infrastructure planning
without inventing a nonexistent image. No task definition exists until a digest is
supplied; the launcher rejects such a deployment before uploading data.

Review and deploy dev:

```powershell
terraform -chdir=a2/infra/envs/dev validate
terraform -chdir=a2/infra/envs/dev plan "-out=compute.tfplan"
terraform -chdir=a2/infra/envs/dev apply compute.tfplan
```

The first compute plan should add infrastructure and leave existing storage
resources unchanged. Always inspect the actual plan instead of assuming counts.

## Execute and verify on Fargate

```powershell
python -m a2.infra.scripts.run_pipeline_s3 clinical --execution fargate
```

The runner verifies dev bucket owner/region, uploads only the cached sit-to-stand
clinical sources to a fresh raw prefix, and starts the Terraform-managed task.
Explicit input/output URIs, segmentation, centimetre units, and 30 Hz are passed as
arguments. It waits for the task to stop and requires exit code zero. It then
hash-checks the uploaded inputs and compares the three S3 output tables with an
independent local mapping. Verification and uploading remain local in this increment.
This original direct-task command supports clinical only. Use the new
[workflow commands](WORKFLOW.md) for either dataset and cloud-side verification.

The task gets temporary credentials from its own IAM role; the runner does not
send personal AWS credentials into the container. The execution role can pull only
the pipeline repository and write its log group. The processing role reads raw
`uploads/` and reads/writes cleaned `runs/`, with no delete, state, recovery-bucket,
IAM, or other-environment permissions. It can list the cleaned bucket because
PyArrow checks its existence with `HeadBucket` when creating output directories;
that metadata permission does not grant object reads outside `runs/`.

Tasks use 1 vCPU and 2 GiB memory, a read-only root filesystem, and dropped Linux
capabilities. No inbound security-group rules are present. Temporary public IPv4
addresses allow outbound HTTPS for image pulls and logs, while S3 uses a gateway
endpoint. There is no NAT gateway, load balancer, or always-running ECS service.
This is a small batch-platform network; a future private database needs its own
private subnet/security-group design.

Logs are under `/movemint/dev/clinical`. A failed run leaves its raw and any partial
cleaned prefix for inspection. Only the final verified summary establishes a
successful run for this original direct-task command. The new Step Functions
workflow records accepted outputs in `SUCCESS.json` and retries with fresh
attempt prefixes; see [attempts and publication](WORKFLOW.md#attempts-and-publication).

## Independent recovery copies

```powershell
python -m a2.infra.scripts.backup_s3
```

This copies all **current** objects from dev raw/cleaned into a fresh prefix of the
independent recovery bucket, checks SHA-256 for every copy, and writes a completed
manifest last. It never deletes or overwrites source objects. It does not archive
historical object versions or delete markers, and it is an explicit snapshot, not
scheduled continuous backup. Stop writes while taking a recovery snapshot.

The manifest records source bucket/key, size, and hash. Preserve release digests,
Terraform configuration, provider locks, and the independent state alongside it.
Before the later production destruction exercise, add an environment-parameterized
backup/restore workflow and actually test restoration. Database backups and restore
are outside this increment; there is no database yet.

## Promote the tested image

After dev verification, promote the same image rather than rebuilding it:

```powershell
Copy-Item a2/infra/envs/dev/release.auto.tfvars a2/infra/envs/prod/release.auto.tfvars
terraform -chdir=a2/infra/envs/prod plan "-out=prod.tfplan"
```

Review that prod uses its own resources and state. Applying production is a separate
deployment; this increment only plans it.

S3/ECR storage and requests, CloudWatch logs, Fargate runtime, and public IPv4 usage
can incur charges. Idle clusters/task definitions do not run containers. No
automatic expiry of recovery snapshots or release images is configured.

## Validation

```powershell
terraform fmt -check -recursive a2/infra
terraform -chdir=a2/infra/foundation validate
terraform -chdir=a2/infra/envs/dev validate
terraform -chdir=a2/infra/envs/prod validate
python -m unittest discover -s a2/infra/tests -q
```

References: [S3 backend and native locking](https://developer.hashicorp.com/terraform/language/backend/s3),
[ECS task roles](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html),
[execution roles](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_execution_IAM_role.html),
[standalone tasks](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/standalone-tasks.html).
