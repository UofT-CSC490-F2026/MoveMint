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
terraform -chdir=infra/foundation init
terraform -chdir=infra/foundation plan -out=foundation.tfplan
terraform -chdir=infra/foundation apply foundation.tfplan
terraform -chdir=infra/foundation output -raw state_bucket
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
aws s3 cp infra/foundation/terraform.tfstate s3://STATE-BUCKET/bootstrap/foundation.tfstate
```
 To manage the foundation from another machine,
restore that file to `infra/foundation/terraform.tfstate` first. Otherwise
Terraform would try to create a second foundation.

**Existing deployment, fresh checkout.** The backend configuration is committed:

```sh
terraform -chdir=infra/envs/dev init "-backend-config=backend.hcl"
terraform -chdir=infra/envs/prod init "-backend-config=backend.hcl"
```

## 2. Publish an image

Docker's Linux engine must be running; the script does not start Docker Desktop.
The build downloads the MediaPipe pose model and checks its SHA-256.

```sh
python -m pip install -r requirements.txt
python -m infra.scripts.publish_image    # add --repository <ECR URL> without the foundation's local state
```

The script:

1. Builds an AMD64 image from a digest-pinned Python base. The build context
   excludes datasets, AWS configuration, Terraform state, and secrets. The image
   runs as UID 10001.
2. Runs real MediaPipe CPU inference on a blank frame, and imports every stage, with
   a read-only root filesystem and non-root scratch volume, before anything is pushed.
3. Pushes a unique tag to the immutable repository, using a short-lived ECR token
   in a temporary Docker config that is removed afterwards.
4. Writes the image digest to `envs/dev/workflow.auto.tfvars`. Commit that file with the code.

Until a digest is set, the variable is `null` and the workflows are simply not
created, so infrastructure can be planned before any image exists.

## 3. Deploy dev

Failure-alert addresses stay out of Git: put `alert_emails = ["you@example.com"]` in
`infra/envs/dev/alerts.local.auto.tfvars` (git-ignored, loaded automatically). Without it,
a plan deletes the existing alert subscriptions.

```sh
terraform -chdir=infra/envs/dev plan -out=dev.tfplan
terraform -chdir=infra/envs/dev apply dev.tfplan
terraform -chdir=infra/envs/dev output -json workflow
terraform -chdir=infra/envs/dev output -json pipeline_workflows    # gold, frontend, training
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
cp infra/envs/dev/workflow.auto.tfvars infra/envs/prod/workflow.auto.tfvars
terraform -chdir=infra/envs/prod plan -out=prod.tfplan
terraform -chdir=infra/envs/prod apply prod.tfplan
```

(PowerShell: use `Copy-Item` in place of `cp`.) Check that the plan creates prod's
own resources and changes nothing in dev.

## 5. The demo web app (prod only)

`modules/app`, called from `envs/prod` only while `api_image` is set in `api.auto.tfvars`. It serves the
whole app from one URL:

```text
Browser ─ CloudFront ─┬─ /*      → S3 site bucket (the built frontend)
                      └─ /api/*  → EC2 t4g.small :8000 (X-Origin-Secret header; SG allows CloudFront only)
EC2 (IMDSv2, SSM, no SSH) ─ Docker: uvicorn backend.app.main:app, 1 worker; /data on its own EBS volume
RDS PostgreSQL 17 db.t4g.micro (private) · Cognito (email codes) · SES (sandbox)
```

One uvicorn worker because live coaching keeps its context in memory. Systemd timers on the host run
`send-alerts` (5 min), `send-reminders` (15 min) and `forget-invites` (daily). About $37/month.

**Before any prod apply, publish or deploy**, check nothing is running: `python -m infra.scripts.deploy_api
--check`. A prod plan should touch only `module.app`; anything else is someone's unapplied change.

First release:

1. Put the email addresses in git-ignored `envs/prod/app.local.auto.tfvars`:
   `app_ses_emails = ["<sender>", "<tester>", ...]`. In the SES sandbox only these can receive email.
2. Publish the API image (arm64 build, smoke test, push, digest pinned in `api.auto.tfvars`):
   `python -m infra.scripts.publish_api_image --model form-analysis-model/artifacts/<name>/model.joblib`.
   `--model` is sit-to-stand; the other exercises' models come from `form-analysis-model/exercise_models.json`,
   and the smoke test fails unless every model loads. Without the foundation's local state, add
   `--repository <account>.dkr.ecr.us-east-2.amazonaws.com/movemint-pipelines`.
3. `python -m infra.scripts.build_cognito_sender` (packages the Lambda that sends Cognito's code emails), then
   `terraform -chdir=infra/envs/prod plan -out=app.tfplan`, then apply. **Click the SES verification email
   for the sender before applying**: Cognito won't create the user pool until the sender is verified.
4. Check `curl -s "$(terraform -chdir=infra/envs/prod output -json app | jq -r .url)/api/health"` → `{"ok": true}`.
5. Frontend: write git-ignored `frontend/.env.production.local` with `VITE_USE_MOCKS=false`,
   `VITE_COGNITO_REGION` and `VITE_COGNITO_CLIENT_ID` (from `terraform output -json app`); then
   `npm --prefix frontend run build` (Node 22), `aws s3 sync frontend/dist s3://<site_bucket> --delete` and
   `aws cloudfront create-invalidation --distribution-id <distribution_id> --paths "/*"`.
6. On the host (`aws ssm start-session --target <instance_id>`, needs the Session Manager plugin):
   `sudo docker exec movemint-api python -m backend.app.migrate create-clinic '{"name":"...","headFirstName":"...","headEmail":"<verified>"}'`.
   The head accepts from the emailed link; then, optionally, fictional patients with two weeks of results:
   `... migrate seed-demo '{"clinicId":"<id from list-clinics>"}'`. Heads invite clinicians in the app.
   Test accounts: the app sends mail for `name+tag@x` to `name@x` (`EMAIL_STRIP_PLUS`), so one verified inbox
   can hold many accounts. This covers Cognito's code emails too (the `cognito_sender` Lambda).

Redeploy (new code or model): steps 2–3 (the plan changes only the `IMAGE` setting), then
`python -m infra.scripts.deploy_api`, which runs the host script through SSM and checks health. Roll back
by putting the previous digest back in `api.auto.tfvars`.

Things that bit the first release:

- The free plan caps RDS backup retention at 1 day.
- Cognito email sign-in codes are 8 digits; sign-up and email-change codes are 6.
- Terraform ignores `user_data` changes, so an edited `containers/api/host/movemint-api.sh` reaches a running
  host only by copying it there (or replacing the instance).
- Gmail often files SES mail from a gmail.com sender under Spam.

Teardown: `app_teardown = true` in `app.local.auto.tfvars`, apply (turns off deletion protection); then
remove `api_image` from `api.auto.tfvars` and apply (destroys `module.app` only). Left behind: `api-*` images
in ECR, AWS Backup recovery points for `/data`, the final RDS snapshot.

## Retired: the clinical-only task

A2's first step ran UI-PRMD as a single Fargate task (`modules/clinical_compute`, its own
image). The silver workflow replaced it, which verifies on AWS and records accepted outputs.
The module was removed; its ECS cluster now lives in `modules/network`, carried over with a
`moved` block so it is not recreated. `evidence/` keeps the original A2 records.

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
   python -m infra.scripts.restore remap --environment dev --target-raw NEW-RAW --target-cleaned NEW-CLEANED
   python -m infra.scripts.restore remap --environment dev --target-raw NEW-RAW --target-cleaned NEW-CLEANED --apply
   python -m infra.scripts.restore verify --environment dev --target-raw NEW-RAW --target-cleaned NEW-CLEANED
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
terraform fmt -check -recursive infra
terraform -chdir=infra/foundation validate
terraform -chdir=infra/envs/dev validate
terraform -chdir=infra/envs/prod validate
python -m unittest discover -s infra/tests -q
```

Plus the module tests in the [README](README.md#tests).

References: [S3 backend and native locking](https://developer.hashicorp.com/terraform/language/backend/s3),
[ECS task roles](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html),
[execution roles](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_execution_IAM_role.html),
[standalone tasks](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/standalone-tasks.html).
