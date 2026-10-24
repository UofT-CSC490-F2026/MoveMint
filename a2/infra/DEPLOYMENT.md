# Deploying the data platform

Procedures for setting up, releasing, and promoting the infrastructure. Run every
command from the repository root with Terraform >= 1.10, AWS CLI v2, an
authenticated AWS identity (`aws login`), and the project's Python environment.
Check `aws sts get-caller-identity` shows the intended account before applying anything.

## Order of stacks

```text
1. foundation/   once per account: state bucket, recovery bucket, image repository, budget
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
python -m a2.infra.scripts.configure_backend dev
python -m a2.infra.scripts.configure_backend prod
```

`configure_backend` writes each environment's `backend.hcl` and `backend.tf` from
the foundation's outputs. Dev and prod get separate state keys in the encrypted,
versioned state bucket, with S3-native locking (`use_lockfile = true`) and the
account pinned through `allowed_account_ids`. If an environment already has local
state, the script first copies it to a versioned safety key, then migrates it.
It refuses to overwrite an existing remote state or abandon a different backend.

The foundation's own state is **local** to whoever created it, because the state
bucket cannot hold the state of the stack that creates it. `configure_backend`
copies it to `bootstrap/foundation.tfstate` in the state bucket; repeat that copy
after every foundation change. To manage the foundation from another machine,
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
python -m a2.infra.scripts.publish_clinical --target workflow    # or --target clinical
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

```sh
terraform -chdir=a2/infra/envs/dev plan -out=dev.tfplan
terraform -chdir=a2/infra/envs/dev apply dev.tfplan
terraform -chdir=a2/infra/envs/dev output -json workflow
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
task, which `run_pipeline_s3 clinical --execution fargate` launches. The workflow
reuses the cluster. The task uses 1 vCPU, 2 GiB, a read-only root filesystem, and
dropped capabilities. Its role reads raw `uploads/` and reads/writes cleaned
`runs/`, with no delete permission. Logs are under `/movemint/<env>/clinical`.
Prefer the workflow, which verifies on AWS and records accepted outputs.

## Network

Tasks run in two subnets with temporary public IPv4 addresses for outbound HTTPS
(image pulls and logs). There are no inbound rules, NAT gateway, load balancer, or
always-running service. S3 traffic goes through a gateway endpoint. A future
private database would need its own private subnets and security groups.

## Recovery snapshots

```sh
python -m a2.infra.scripts.backup_s3
```

This copies every **current** object in dev's raw and cleaned buckets to a new
prefix in the recovery bucket, checks each copy's SHA-256, and writes the snapshot
manifest last. It never changes the source. It does not copy older object versions
or delete markers, and it runs only when invoked. Stop writes while it runs.
Keep release digests, Terraform configuration, and provider locks with a snapshot.

The script currently snapshots dev only, and there is no restore script yet;
both are needed before the production recovery exercise.

## Costs

S3 and ECR storage and requests, CloudWatch logs, Fargate runtime, Step Functions
transitions, and public IPv4 addresses incur charges. Idle clusters and task
definitions cost nothing. Recovery snapshots and release images are never expired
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
