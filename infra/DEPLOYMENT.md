# Deploying MoveMint

Procedures for setting up, releasing, and promoting the data platform and the web app. Run every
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
                      └─ /api/*  → VPC origin → EC2 t4g.small :8000 (private IP; X-Origin-Secret header)
EC2 (IMDSv2, SSM, no SSH) ─ Docker: uvicorn backend.app.main:app, 1 worker; /data on its own EBS volume
RDS PostgreSQL 17 db.t4g.micro (private) · Cognito (email codes) · SES (sandbox)
```

One uvicorn worker because live coaching keeps its context in memory. Systemd timers on the host run
`send-alerts` (5 min), `send-reminders` (15 min) and `forget-invites` (daily). About $37/month.

**Before any prod apply, publish or deploy**, check nothing is running: `python -m infra.scripts.deploy_api
--check`. A prod plan should touch only `module.app`; anything else is someone's unapplied change.

### Releasing a change

Every command is one line, run from the repository root, and the same in PowerShell and zsh.

**Once per machine.** AWS CLI signed in to account 755610386764 (`aws sts get-caller-identity`), Docker running,
Python with `requirements.txt`, Node 22, Terraform >= 1.10.

1. `terraform -chdir=infra/envs/prod init -backend-config=backend.hcl`
2. `infra/envs/prod/app.local.auto.tfvars` (git-ignored) with **exactly** the live SES list, sender first; any other
   list or order makes the plan delete identities or change the sender. The sender is
   `aws ssm get-parameter --region us-east-2 --name /movemint-prod/api/NOTIFY_FROM_EMAIL --query Parameter.Value --output text`,
   the rest `aws sesv2 list-email-identities --region us-east-2 --query "EmailIdentities[].IdentityName"`:
   `app_ses_emails = ["<sender>", "<the others>"]`. In the SES sandbox only these can receive email.

**Before every release**, check nothing is running (`python -m infra.scripts.deploy_api --check` → `Running
workflows: none`), and that main's "Release check" passed for what you're releasing.

| What changed | Run |
|---|---|
| `backend/`, `data_pipeline/`, `form-analysis-heuristic/`, `form-analysis-model/form_analysis/`, a migration | A |
| `frontend/` | B |
| `exercises/*.json` (both sides read them) | A, then B |
| A newly trained model | C, then A |
| `infra/modules/app/` or `infra/envs/prod/` Terraform | plan and apply as in A (read the whole plan) |
| `infra/containers/api/host/movemint-api.sh` | copy it to the host, see below (Terraform ignores `user_data` changes) |

**A. API** (code, migrations, models; ~10 min, ~30 s without the API):

1. `python -m infra.scripts.publish_api_image --repository 755610386764.dkr.ecr.us-east-2.amazonaws.com/movemint-pipelines`
   Serves the sit-to-stand model named in `api.auto.tfvars`'s release note (`--model` for another) and the models
   `form-analysis-model/exercise_models.json` lists. Builds arm64, smoke-tests every model, pushes, pins the digest in
   `api.auto.tfvars`. With the foundation's local state, `--repository` can be left out.
2. `python -m infra.scripts.build_cognito_sender`, then `terraform -chdir=infra/envs/prod plan -out=app.tfplan`.
   Expect `1 to change` (`setting["IMAGE"]`). Anything else is an unapplied change of someone's: stop and ask.
3. `terraform -chdir=infra/envs/prod apply app.tfplan`
4. `python -m infra.scripts.deploy_api` → `Deployed sha256:…`, then the live checks: health through CloudFront, the
   database revision and every model loading in the running container, and Cognito's signing keys. Migrations run
   here, before the new container starts.
5. Commit `infra/envs/prod/api.auto.tfvars`, so main says what's live. If you passed `--model`, update the
   sit-to-stand entry of `EXPECTED` in `form-analysis-model/tests/test_released_models.py` (SHA-256 and
   example-rep score) in the same commit. Other models change in the PR that edits `exercise_models.json`, which
   updates `EXPECTED` too.

Roll back: the previous digest back in `api.auto.tfvars` (`git log -p infra/envs/prod/api.auto.tfvars`), steps 2–4.

**B. Frontend** (~2 min, no downtime): `python -m infra.scripts.deploy_frontend`. It builds with the settings from
`terraform output app` (not `frontend/.env*`, and any `VITE_DEV_TOKEN` there is overridden), then runs
`npm run check:bundle` (the same check as CI: no mock or developer code, no dev token, entry under 400 kB) and
refuses a bundle built for another Cognito client. It saves the live page to `index.rollback.html`, uploads assets
first (the `.wasm` files and the web app manifest with their own content types, which browsers need) and
`index.html` last, and invalidates CloudFront. Roll back: `python -m infra.scripts.deploy_frontend --rollback`.

The security headers (Content-Security-Policy, still report-only, and Permissions-Policy) come from CloudFront
(`infra/modules/app/web.tf`), so a change to them is a Terraform release, not this one. After one, open a
camera session and check the console: any "Content-Security-Policy-Report-Only" line is something the CSP would
block. When a release shows none, rename the header there to `Content-Security-Policy` to enforce it.

**C. A trained model.** `python -m infra.scripts.workflow promote <train-run> --name <name>` copies it to
`form-analysis-model/artifacts/<name>/`. Sit-to-stand: pass it as A's `--model` (the release note then names
it). Shoulder abduction or side leg raise: point its entry in `form-analysis-model/exercise_models.json` at it. Commit both, then A; the smoke test
fails the publish if any model doesn't load.

**Host script.** `aws ssm start-session --target <instance_id>`, write the new
`/opt/movemint/movemint-api.sh`, then `python -m infra.scripts.deploy_api`.

**First release only** (an empty `module.app`): the setup above, with your own SES list. Pass A's `--model`, since
there is no release note yet. **Click the SES verification email for the sender before applying**: Cognito won't
create the user pool until the sender is verified. After A and B, make the first clinic on the host
(`aws ssm start-session --target <instance_id>`, needs the Session Manager plugin):
`sudo docker exec movemint-api python -m backend.app.migrate create-clinic '{"name":"...","headFirstName":"...","headEmail":"<verified>"}'`.
The head accepts from the emailed link; heads invite clinicians in the app. Optionally, fictional patients with two
weeks of results: `... migrate seed-demo '{"clinicId":"<id from list-clinics>"}'`, or demo accounts as in
[Who is in the app](#who-is-in-the-app).
Test accounts: mail for `name+tag@x` goes to `name@x` (`EMAIL_STRIP_PLUS`, Cognito's code emails included), so one
verified inbox can hold many accounts.

### Who is in the app

Only the SES list can sign up (`name+tag@x` counts as `x`): a pre sign-up Lambda (`modules/app/cognito_allowlist`)
refuses any other address before Cognito makes a login or sends a code. To let someone in, add their inbox to
`app_ses_emails`, apply, and have them click the SES verification email.

**Opening sign-up (free accounts).** `app_open_sign_up = true` in `app.local.auto.tfvars` lets anyone make a free
account. Do it only after SES has production access (SES console > Account dashboard > Request production access,
which AWS takes a day or more to answer): in the sandbox, strangers would sign up and never get their code, and
unwell alerts to their emergency contacts wouldn't arrive either. Check with
`aws sesv2 get-account --region us-east-2 --query ProductionAccessEnabled` (must be `true`), then apply and
redeploy the frontend (`deploy_frontend` reads it into `VITE_OFFER_FREE_ACCOUNTS`, which shows the "Create a free account"
buttons). Back to invite-only: set it to `false`, apply and redeploy the frontend.

**Free accounts for a demo, still invite-only.** `app_offer_free_accounts = true` (leave `app_open_sign_up`
`false`) shows the "Create a free account" buttons while the allowlist stays on: `app_ses_emails` inboxes can make
a free account; anyone else is stopped at the email step with "MoveMint isn't open for new accounts yet". It only
changes the `app` output, so: `terraform plan` (output only), apply, then `python -m infra.scripts.deploy_frontend`.
No API redeploy or migration. The API limits free sign-ups to 10 an hour per address
(`backend/app/ratelimit.py`); Cognito's own sign-up has only its built-in limits.

`python -m infra.scripts.demo_users list`: every clinic and user, with their sign-in email, role, clinic and how much
data they hold (counts only).

Demo accounts people can sign in to: copy `infra/envs/prod/demo-users.example.json` to a git-ignored
`demo-users.local.json`, put real addresses in, then `python -m infra.scripts.demo_users seed --file infra/envs/prod/demo-users.local.json`.
It makes each Cognito login (no invitation email) and the app account: clinicians in the clinic; patients with a plan,
baselines and N days of results, under the clinician they name. Only SES-verified inboxes get the sign-in code, so it
refuses other addresses; `name+tag@x` counts as `x`'s inbox. Running it again skips who is already there.

`python -m infra.scripts.demo_users remove --email <email>`: a patient is deleted with all their data (as when they
delete their own account); a clinician leaves the clinic and their care teams and can no longer sign in, and their
notes and approvals stay. A clinic's last head, or someone's main clinician, is refused until that's changed in the app.
Then the Cognito login is deleted (`--keep-login` keeps it).

### CI

`.github/workflows/`: **App tests** (backend on Postgres, pipelines, models, frontend, Playwright e2e), **Terraform
checks**, **Release check** and **Coverage** run on every PR and again in the merge queue (on the PR merged with the
latest main, so only a PR without conflicts gets there), and on "Run workflow" for any branch. Coverage also runs on
pushes to main to publish its badges. Release check builds and smoke-tests the API image and builds the frontend, without pushing or
uploading; its `plan` job (Run workflow only) runs a read-only prod plan and fails on a delete or replace.

One-time setup (an admin):

1. The merge queue, from `.github/rulesets/main.json` (PRs only into main, its six required checks, squash through the
   queue; admins can bypass): `gh api repos/UofT-CSC490-F2026/MoveMint/rulesets --method POST --input .github/rulesets/main.json`.
   Members then press "Merge when ready" instead of "Merge". Change it in Settings > Rules > Rulesets.
2. For the plan: apply prod once (`ci.tf` adds the GitHub OIDC provider and a read-only role), then Settings >
   Environments > New `prod-plan` with required reviewers and deployment branches limited to `main` (the role can read
   the state's secrets, so no branch's own workflow code may run with it); environment secret `AWS_PLAN_ROLE_ARN` =
   `terraform -chdir=infra/envs/prod output -raw ci_plan_role_arn` (a secret, so logs mask the account ID);
   environment secret `APP_SES_EMAILS` = the `app_ses_emails` list as JSON (`["<sender>", ...]`). The repository is
   public, so Actions logs are too: the plan prints only addresses and actions, with every email address replaced by
   `<email>`.

Operational notes from the first release:

- The free plan caps RDS backup retention at 1 day.
- Cognito email sign-in codes are 8 digits; sign-up and email-change codes are 6.
- Terraform ignores `user_data` changes, so an edited `containers/api/host/movemint-api.sh` reaches a running
  host only by copying it there (or replacing the instance).
- Gmail often files SES mail from a gmail.com sender under Spam.

### Teardown and restore

Teardown (`<date>` below is the teardown date, e.g. `2026-12-31`):

1. `python -m infra.scripts.demo_users export --file infra/envs/prod/logins.local.json`. Cognito has no
   backup, so this (every login's email and `sub`) is what a restore re-links users from. It is also stored
   in the `movemint-prod-app-logins` secret, so anyone with deploy access can restore.
2. Stop the host and snapshot `/data`. With the host stopped, `/data` matches the database's final snapshot;
   unlike the daily recovery points (14 days), this snapshot doesn't expire:
   - `aws ec2 stop-instances --region us-east-2 --instance-ids <instance_id>` (`terraform output app`), then
     `aws ec2 wait instance-stopped --region us-east-2 --instance-ids <instance_id>`
   - `aws ec2 describe-volumes --region us-east-2 --filters Name=tag:Name,Values=movemint-prod-api-data --query "Volumes[0].VolumeId"`
   - `aws ec2 create-snapshot --region us-east-2 --volume-id <vol-...> --description "movemint /data at teardown <date>" --tag-specifications "ResourceType=snapshot,Tags=[{Key=Name,Value=movemint-prod-api-data-teardown}]"`,
     then `aws ec2 wait snapshot-completed --region us-east-2 --snapshot-ids <snap-...>`
3. In `app.local.auto.tfvars`: `app_teardown = true` and `app_final_snapshot_name = "movemint-prod-app-final-<date>"`
   (each teardown keeps its own snapshot). Apply (turns off deletion protection); then remove `api_image` from
   `api.auto.tfvars` and apply (destroys `module.app` only).

Left behind: the final RDS snapshot, the `/data` teardown snapshot, the `movemint-prod-app-logins` secret
(about $0.40/month), the daily `/data` recovery points in `movemint-backups` (14 days), `api-*` images in ECR,
and the export file. Everything else (Cognito pool, host, CloudFront, site bucket) is recreated empty and
refilled below.

Restore (the same release, from the repository root):

1. Find the `/data` snapshot: `aws ec2 describe-snapshots --region us-east-2 --owner-ids self --filters
   Name=tag:Name,Values=movemint-prod-api-data-teardown --query "sort_by(Snapshots, &StartTime)[-1].SnapshotId"`.
2. In `app.local.auto.tfvars`: `app_teardown = false`, remove `app_final_snapshot_name`, and add
   `app_restore_db_snapshot = "movemint-prod-app-final-<date>"` and `app_restore_data_snapshot = "snap-..."`.
   Put `api_image` back in `api.auto.tfvars` (the same digest), plan (only `module.app` is created) and apply.
   The database and `/data` start from the snapshots; Terraform reads them only at creation, so later applies
   leave them alone.
3. `python -m infra.scripts.deploy_api` (migrations are a no-op on a restored database), then
   `python -m infra.scripts.deploy_frontend`.
4. Teardown deleted the SES identities, so each `app_ses_emails` inbox gets AWS's verification email again:
   click them (or nobody gets a sign-in code). Then `python -m infra.scripts.demo_users relink` recreates each
   login in the new pool and points the app's user at it. It refuses if two users would share a login, and
   fails if any exported login or app user is left unmatched (`notFound`, `notInExport`).
5. Check: `python -m infra.scripts.demo_users list` shows every user with their email and data counts as before
   teardown; sign in as one patient and one clinician.
6. Remove the two `app_restore_*` lines (a plan then shows no changes). Delete the export file and the secret
   (`aws secretsmanager delete-secret --region us-east-2 --secret-id movemint-prod-app-logins
   --force-delete-without-recovery`).

## Retired: the clinical-only task

A2's first step ran UI-PRMD as a single Fargate task (`modules/clinical_compute`, its own
image). The silver workflow replaced it, which verifies on AWS and records accepted outputs.
The module was removed; its ECS cluster now lives in `modules/network`, carried over with a
`moved` block so it is not recreated. `evidence/` keeps the original A2 records.

## Network

Tasks run in two subnets with temporary public IPv4 addresses for outbound HTTPS
(image pulls and logs). There are no inbound rules, NAT gateway, load balancer, or
always-running service. S3 traffic goes through a gateway endpoint.

The demo API host: CloudFront reaches it through a VPC origin, by its private IP inside AWS, and its security
group admits only CloudFront's `CloudFront-VPCOrigins-Service-SG`. The host keeps a public IP for outbound calls
only (ECR, SSM, Secrets Manager, Logs, SES, Cognito's signing keys), which avoids a NAT gateway (about $32/month).
RDS sits in its own subnets with no internet route, not publicly accessible, and accepts only the API's security
group. Browsers reach CloudFront over HTTPS; the CloudFront-to-host hop stays inside AWS's network. Next steps as
usage grows: TLS on the origin and moving the host to a private subnet behind VPC endpoints.

## Backups and restore

This section is the pipeline's data buckets. The web app (database, `/data`, Cognito users) is in
[Teardown and restore](#teardown-and-restore).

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
