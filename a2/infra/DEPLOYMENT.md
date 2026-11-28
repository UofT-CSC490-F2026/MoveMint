# Deploying the data platform

Procedures for setting up, releasing, and promoting the infrastructure. Run every
command from the repository root with Terraform >= 1.10, AWS CLI v2, an
authenticated AWS identity (`aws login`), and the project's Python environment.
Check `aws sts get-caller-identity` shows the intended account before applying anything.

## Order of stacks

```text
1. foundation/   once per account: state bucket, backup vault, image repository, budget
2. envs/dev/     storage, network, compute, workflow
3. envs/prod/    the same modules, promoted with images already tested in dev
```

The foundation lives outside both environments and is never destroyed with
them. Its buckets and repository have `prevent_destroy` and refuse deletion while
they hold data. This protects against deleting an environment, not against account
loss or a malicious administrator. Keep it out of the production recovery exercise.

## 1. Foundation and remote state

**New account only.** Do not create a second foundation for an existing deployment.

```sh
terraform -chdir=a2/infra/foundation init
terraform -chdir=a2/infra/foundation plan -out=foundation.tfplan
terraform -chdir=a2/infra/foundation apply foundation.tfplan
terraform -chdir=a2/infra/foundation output -raw state_bucket
```

Put that bucket name in `envs/dev/backend.hcl` and `envs/prod/backend.hcl`, then
run the fresh-checkout `init` below. Dev and prod use separate state keys in the
encrypted, versioned state bucket, with S3-native locking (`use_lockfile = true`)
and the account pinned through `allowed_account_ids`. Both files are committed, so
this edit happens once per account.

The foundation's own state is **local** to whoever created it, because the state
bucket cannot hold the state of the stack that creates it. Copy it to the state
bucket after creating the foundation and after every foundation change:

```sh
aws s3 cp a2/infra/foundation/terraform.tfstate s3://STATE-BUCKET/bootstrap/foundation.tfstate
```
 To manage the foundation from another machine,
restore that file to `a2/infra/foundation/terraform.tfstate` first. Otherwise
Terraform would try to create a second foundation.

**Existing deployment, fresh checkout.** The backend configuration is committed:

```sh
terraform -chdir=a2/infra/envs/dev init "-backend-config=backend.hcl"
terraform -chdir=a2/infra/envs/prod init "-backend-config=backend.hcl"
```

## 2. Publish an image

Docker's Linux engine must be running; the script does not start Docker Desktop.
The workflow image also needs the local `a2/models/pose_landmarker_full.task`
(see [model setup](../pipelines/README.md#extract-youtube-poses-with-mediapipe)).

```sh
python -m pip install -r requirements.txt
python -m a2.infra.scripts.publish_image --target workflow    # or --target clinical
```

The script:

1. Builds an AMD64 image from a digest-pinned Python base. The build context
   excludes datasets, AWS configuration, Terraform state, and secrets. The image
   runs as UID 10001.
2. For the workflow image, runs real MediaPipe CPU inference on a blank frame with
   a read-only root filesystem and non-root scratch volume, before anything is pushed.
3. Pushes a unique tag to the immutable repository, using a short-lived ECR token
   in a temporary Docker config that is removed afterwards.
4. Writes the image digest to `envs/dev/workflow.auto.tfvars` (or
   `release.auto.tfvars` for the clinical image). Commit that file with the code.

Until a digest is set, the variable is `null` and the workflow (or clinical task)
is simply not created, so infrastructure can be planned before any image exists.

## 3. Deploy dev

Failure-alert addresses stay out of Git: put `alert_emails = ["you@example.com"]` in
`a2/infra/envs/dev/alerts.local.auto.tfvars` (git-ignored, loaded automatically). Without it,
a plan deletes the existing alert subscriptions.

```sh
terraform -chdir=a2/infra/envs/dev plan -out=dev.tfplan
terraform -chdir=a2/infra/envs/dev apply dev.tfplan
terraform -chdir=a2/infra/envs/dev output -json workflow
terraform -chdir=a2/infra/envs/dev output -json pipeline_workflows    # gold, frontend, training
```

Always read the plan before applying. Existing buckets must never be replaced; a
plan that destroys a bucket means something is wrong. Let running executions
finish before releasing a new image: a release creates new task revisions and
changes which revisions the workflow may run.

Then run a pipeline as described in [WORKFLOW.md](WORKFLOW.md) and confirm it
publishes `SUCCESS.json`.

## 4. Promote to prod

Promote the exact image tested in dev rather than rebuilding it:

```sh
cp a2/infra/envs/dev/workflow.auto.tfvars a2/infra/envs/prod/workflow.auto.tfvars
cp a2/infra/envs/dev/release.auto.tfvars a2/infra/envs/prod/release.auto.tfvars
terraform -chdir=a2/infra/envs/prod plan -out=prod.tfplan
terraform -chdir=a2/infra/envs/prod apply prod.tfplan
```

(PowerShell: use `Copy-Item` in place of `cp`.) Check that the plan creates prod's
own resources and changes nothing in dev.

## Clinical-only task

`modules/clinical_compute` holds the ECS cluster and the original clinical-only
task from the first deployment step. The workflow reuses the cluster; no script
launches the clinical-only task any more. The task uses 1 vCPU, 2 GiB, a read-only root filesystem, and
dropped capabilities. Its role reads raw `uploads/` and reads/writes cleaned
`runs/`, with no delete permission. Logs are under `/movemint/<env>/clinical`.
Prefer the workflow, which verifies on AWS and records accepted outputs.

## Network

Tasks run in two subnets with temporary public IPv4 addresses for outbound HTTPS
(image pulls and logs). There are no inbound rules, NAT gateway, load balancer, or
always-running service. S3 traffic goes through a gateway endpoint. A future
private database would need its own private subnets and security groups.

## Backups and restore

`modules/backup` gives each environment a daily AWS Backup plan (05:00 UTC) for
its raw and cleaned buckets. It keeps recovery points for 14 days in dev and 35 in
prod (`backup_retention_days` in each root's `locals`). The points go into the
foundation's `movemint-backups` vault, so they survive destroying the environment
or its buckets. AWS Backup copies every object version the bucket holds at backup
time, so the exact versions pinned by run manifests and success records are kept.
A restore writes them back with **new** version IDs, though, so those records need
repairing afterwards (step 3 below).

The foundation also opts the account into AWS Backup for S3 in its region. Apply
the foundation before the first environment plan that includes `modules/backup`,
because the environment looks the vault up by name.

To restore:

1. Start a restore job for each bucket's recovery point (console: **AWS Backup >
   Vaults > movemint-backups**, or `aws backup start-restore-job`). Use the
   environment's `movemint-<env>-data-backup` role and restore into **new** buckets,
   never live ones. The live cleaned bucket refuses rewritten `SUCCESS.json` versions.
2. Wait for both jobs to complete.
3. Repair the run records. Preview first, then apply and verify:

   ```sh
   python -m a2.infra.scripts.restore remap --environment dev --target-raw NEW-RAW --target-cleaned NEW-CLEANED
   python -m a2.infra.scripts.restore remap --environment dev --target-raw NEW-RAW --target-cleaned NEW-CLEANED --apply
   python -m a2.infra.scripts.restore verify --environment dev --target-raw NEW-RAW --target-cleaned NEW-CLEANED
   ```

   `remap` matches every pinned reference to a restored version by key and SHA-256,
   rewrites each manifest, receipt and success record as a new version (in dependency
   order, so a gold manifest pins the rewritten silver record), and swaps in the new
   bucket names. It stops at the first reference with no matching restored content.
   `verify` follows every accepted run's references and checks each object's SHA-256
   and size.
4. Run a workflow against the restored buckets before pointing an environment at
   them. To adopt them, set their names in the root's `recovery.auto.tfvars.json`
   and bring them into Terraform state with `terraform import`, then plan and check
   that nothing else would be replaced.

The foundation's `recovery` bucket holds earlier hash-verified manual snapshots.
Nothing writes to it any more; it is kept because it still holds data.

## Costs

S3 and ECR storage and requests, CloudWatch logs, Fargate runtime, Step Functions
transitions, and public IPv4 addresses incur charges. Idle clusters and task
definitions cost nothing. AWS Backup bills for recovery-point storage until each point
expires. Release images are never expired
automatically.

## Validate before a pull request

```sh
terraform fmt -check -recursive a2/infra
terraform -chdir=a2/infra/foundation validate
terraform -chdir=a2/infra/envs/dev validate
terraform -chdir=a2/infra/envs/prod validate
python -m unittest discover -s a2/infra/tests -q
```

Plus the module tests in the [README](README.md#tests).

References: [S3 backend and native locking](https://developer.hashicorp.com/terraform/language/backend/s3),
[ECS task roles](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html),
[execution roles](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_execution_IAM_role.html),
[standalone tasks](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/standalone-tasks.html).
