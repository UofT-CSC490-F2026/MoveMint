# MoveMint infrastructure: data platform

Dev and prod share reusable storage, network, compute, and workflow modules, with
separate S3 state keys and locking. An independent foundation holds Terraform
state, recovery snapshots, and immutable container images. Raw and cleaned data
remain in S3. A manually launched Step Functions workflow runs clinical or
YouTube processing, verifies outputs, and publishes the accepted attempt.

See [deployment and recovery foundation](DEPLOYMENT.md) for bootstrap, image
publishing, environment promotion, permissions, and running clinical compute on AWS.
The data platform is the A2 scope; web-app hosting is not included.
See [manual workflows](WORKFLOW.md) for complete input manifests, launch commands,
fresh attempt prefixes, and conditional success records.

## What is configured

- All four S3 Block Public Access settings.
- Bucket-owner-enforced ownership, disabling ACLs.
- Explicit default SSE-S3 encryption (AES256); no customer-managed KMS key.
- Versioning, preserving previous object versions.
- A bucket policy denying HTTP for non-service principals. AWS service principals
  are excluded from this transport deny as AWS recommends; they receive no access
  grant from this policy.
- Project, environment, data-layer and management tags.
- `force_destroy = false`: Terraform refuses to empty populated buckets.

There are no public or cross-account grants. Existing IAM permissions still
determine which authenticated users/roles can access data. A signed-in identity
does not automatically have S3 permissions. The storage module does not create
users or attach account permissions. The clinical-compute module creates separate,
scoped execution and pipeline task roles with the required bucket/prefix access.

Bucket names start with movemint-dev-raw-, movemint-dev-cleaned-, etc.
Terraform adds a unique suffix; always use outputs rather than guessing names.

## Alerts, budget, and task sizing

- **Failure alerts:** each environment's workflow has an SNS topic that emails
  `alert_emails` when an execution fails, times out, or is aborted. Each address
  must click AWS's confirmation email once before alerts arrive.
- **Budget:** the foundation creates one account-wide monthly budget (default
  25 USD) when `budget_emails` is set. It emails at 80% of actual spend and when
  forecast spend exceeds the limit. Dev and prod share the account, so it covers both.
- **Task sizing:** the workflow module's `task_cpu`, `task_memory_mib`,
  `ephemeral_storage_gib`, `stage_timeout_seconds`, and `execution_timeout_seconds`
  default to the tested values (1 vCPU, 4 GiB, 20/20/10-minute stages, 2-hour
  executions). Raise them in an environment's module call when larger inputs need it.

Pass addresses at plan time instead of committing personal emails:

```powershell
$env:TF_VAR_alert_emails = '["you@example.com"]'    # envs/dev or envs/prod
$env:TF_VAR_budget_emails = '["you@example.com"]'   # foundation
```

## Deploy development from PowerShell

Run these commands in your own authenticated terminal from the repository root.
Check that the first command shows the intended AWS account:

```powershell
aws sts get-caller-identity
terraform -chdir=a2/infra/envs/dev init "-backend-config=backend.hcl"
terraform -chdir=a2/infra/envs/dev fmt -check
terraform -chdir=a2/infra/envs/dev validate
terraform -chdir=a2/infra/envs/dev plan -out=storage.tfplan
terraform -chdir=a2/infra/envs/dev apply storage.tfplan
terraform -chdir=a2/infra/envs/dev output
```

For an existing named AWS profile, select it with
`$env:AWS_PROFILE = "your-working-profile"` before running these commands.
If you used `aws login` with the default profile, no named profile is needed.
Never put credentials into Terraform files. A provider credential error after
a successful CLI login may indicate provider/SDK credential compatibility; resolve
that authentication issue before applying.

Both environment defaults are us-east-2, matching the existing dev deployment
and the foundation's ECR repository. A different compute region needs a matching
repository and reviewed configuration. Do not change region after deployment
without reviewing the effect on existing resources.

Review the actual plan before applying; an existing dev deployment must preserve
the original bucket resource addresses and names. The full deployment sequence is
in [DEPLOYMENT.md](DEPLOYMENT.md). Production is configured and planned separately.

## Verify in AWS

After applying, get the names and check settings:

```powershell
$buckets = terraform -chdir=a2/infra/envs/dev output -json bucket_names | ConvertFrom-Json
aws s3api get-public-access-block --bucket $buckets.raw
aws s3api get-bucket-ownership-controls --bucket $buckets.raw
aws s3api get-bucket-encryption --bucket $buckets.raw
aws s3api get-bucket-versioning --bucket $buckets.raw
aws s3api get-bucket-policy --bucket $buckets.raw
aws s3api get-public-access-block --bucket $buckets.cleaned
aws s3api get-bucket-ownership-controls --bucket $buckets.cleaned
aws s3api get-bucket-encryption --bucket $buckets.cleaned
aws s3api get-bucket-versioning --bucket $buckets.cleaned
aws s3api get-bucket-policy --bucket $buckets.cleaned
```

Expect every public-access block flag to be true, ownership BucketOwnerEnforced,
encryption AES256, versioning Enabled, and the transport deny in each policy.

## Pipeline locations

Use one development command to upload samples, execute pipelines locally against
S3, and verify their outputs:

```powershell
.venv/Scripts/python.exe -m a2.infra.scripts.run_pipeline_s3 clinical
.venv/Scripts/python.exe -m a2.infra.scripts.run_pipeline_s3 youtube
.venv/Scripts/python.exe -m a2.infra.scripts.run_pipeline_s3 all
```

`run_pipeline_s3.py` contains both dataset workflows and selects which to run.
`s3_runtime.py` shares Terraform output discovery, bucket owner/region checks,
temporary credential handling, fresh run prefixes, and uploads. Clinical and
YouTube functions retain their own input selection and processing calls.
`verify_pipeline_s3.py` shares source hashing, table read-back, and canonical
validation, with additional checks for each dataset. None of these scripts
applies Terraform.

`all` checks both datasets' local prerequisites first, sets up credentials once,
then runs clinical followed by YouTube with separate run prefixes. Each verified
run prints its own JSON summary. If a stage fails, execution stops with a nonzero
exit code; completed and partial S3 objects remain for inspection. A failed second
dataset does not undo the first. Both datasets still run on your computer.

Run runner regression checks without an AWS connection:

```powershell
python -m unittest discover -s a2/infra/tests -q
```

Each Terraform module has `terraform test` checks under `modules/<name>/tests/`.
They run against a mocked AWS provider, so they need no credentials and create
nothing. They check security settings (private, encrypted, versioned buckets;
HTTPS-only egress; immutable images), per-stage IAM write paths, and variable
validation:

```powershell
foreach ($module in "storage", "network", "workflow", "foundation") {
  terraform -chdir=a2/infra/modules/$module init -input=false
  terraform -chdir=a2/infra/modules/$module test
}
```

### Run the clinical pipeline against development S3

From the repository root in your authenticated PowerShell terminal:

```powershell
.venv/Scripts/python.exe -m a2.infra.scripts.run_pipeline_s3 clinical
```

This script reads the dev bucket names from Terraform outputs, verifies their
owner against the signed-in account, and discovers their actual region through
the shared S3 runtime. Use a Python environment with the repository requirements
installed. This command replaces the former dataset-specific runner scripts.

For each invocation it creates a UTC timestamp and random suffix, then uploads
only `Kinect/Positions/m05_*.txt` and `Kinect/Angles/m05_*.txt` from the segmented
sample directory through PyArrow. Source selection is shared with the clinical
verifier, so upload and verification use the same file set. Symlink inputs are
rejected before uploading. The directory tree is preserved under the destination:

```text
raw bucket/
  uploads/clinical-<UTC>-<unique>/UI-PRMD/Segmented/
    Kinect/Positions/m05_...txt
    Kinect/Angles/m05_...txt
cleaned bucket/
  runs/clinical-<UTC>-<unique>/ui_prmd/
    recordings.parquet
    pose_frames.parquet
    rep_annotations.parquet
```

The script calls `a2.pipelines.clinical.run_pipeline(...)` directly with explicit
S3 input/output URIs, segmented data, centimetres, and 30 Hz, without loading a
settings file or starting another Python process. Python runs on your
computer; input reads and output writes go directly through PyArrow's S3 storage.
No other exercises, Vicon data or videos are uploaded. Every run gets fresh raw
and cleaned prefixes; rerunning does not overwrite earlier runs, but does store
another copy of the selected source data.

For compatibility with PyArrow's credential provider, the script captures
`aws configure export-credentials --format process` in memory and supplies the
credentials through process environment variables to Python. It prints no
credentials, writes none to disk, and restores prior environment values on exit.
These credentials expire; the script does not refresh them during a run.

To run processing on AWS instead of locally:

```powershell
python -m a2.infra.scripts.run_pipeline_s3 clinical --execution fargate
```

This uses the deployed immutable container and task role; uploads and final
independent verification still run locally. See [deployment instructions](DEPLOYMENT.md).

Verification reads every uploaded file back and compares SHA-256 hashes with the
local files. It reads all three Parquet tables from S3, checks schemas, provenance
and canonical integrity, and compares them with a separately mapped local source.
The final JSON summary reports verified input counts, bytes and output row counts.
This adds S3 read requests to the run. Failed runs can leave partial files; only
use outputs after verification succeeds. No IAM changes are made by this script.

To verify an existing clinical run independently using the combined verifier:

```powershell
python -m a2.infra.scripts.verify_pipeline_s3 clinical --raw s3://RAW-BUCKET/uploads/RUN/UI-PRMD/Segmented --cleaned s3://CLEANED-BUCKET/runs/RUN --local-source a2/data/sample-raw-data/UI-PRMD/Segmented
```

Standalone verification requires credentials available to PyArrow. The run command
sets these up automatically through the shared S3 runtime.

The current sample uses inferred centimetre units and adapter coordinate
assumptions described in the pipeline README; successful storage validation does
not establish clinical calibration.

Verified development run on October 23, 2026:

- Region: `us-east-2` (discovered from the deployed buckets).
- Run ID: `clinical-20261023T214215Z-391a57bc`.
- Raw bucket: `movemint-dev-raw-8e742d69cf8caccb807928ce66`.
- Cleaned bucket: `movemint-dev-cleaned-09e1d2919f67d893f0c0b68367`.
- All 400 uploaded files (24,174,166 bytes) passed SHA-256 verification.
- Outputs: 200 recording rows, 18,808 pose-frame rows, 200 repetition annotations,
  covering 10 participants.
- All three S3 tables passed schema/metadata and canonical integrity validation,
  and exactly matched tables mapped independently from the local source.

Use the folder layout above with this run ID to locate the objects in S3.
This records a completed run, not a guarantee that those objects will be retained.

Use the raw output URI as a base for a deliberately uploaded dataset, for example
`s3://RAW-BUCKET/ui-prmd/Segmented`. Use a fresh run prefix in the cleaned bucket
as `PIPELINE_OUTPUT_URI`, for example `s3://CLEANED-BUCKET/runs/run-001`.
The clinical writer appends `ui_prmd` and refuses overwrites.
See [pipeline instructions](../pipelines/README.md) for details.
Video extraction accepts S3 inputs through temporary local staging. Creating
buckets does not provision compute or launch either pipeline.

## Run YouTube pose extraction against development S3

From the repository root in an authenticated terminal:

```powershell
.venv/Scripts/python.exe -m a2.infra.scripts.run_pipeline_s3 youtube
```

This integration runner uses the current curated manifest, already downloaded
source videos/sidecars, and the local MediaPipe model. It uploads each source
video once, plus its sidecar and the editable manifest, to a fresh
`uploads/youtube-<UTC>-<unique>/youtube/` prefix in the dev raw bucket. It reads
those files back into temporary local staging through the reusable
`a2.pipelines.youtube_pose.run_pipeline(...)` function, also used by the pipeline
CLI. Local staging is required by the current PyAV decoder; this is not direct
video streaming from S3. Temporary staging is removed on success or failure.

MediaPipe runs locally on every annotated clip, using the current manifest's
reviewed repetition labels without modifying annotations. The shared writer
validates and writes the three canonical tables directly to
`runs/youtube-<UTC>-<unique>/youtube/` in the dev cleaned bucket. Recording rows
reference durable raw S3 video URIs rather than temporary staging paths. Original
video times, clip offsets and inference provenance remain in Parquet metadata.

The runner calls the separate `verify_pipeline_s3.py` verifier after processing.
It reads back the raw sources and checks video/sidecar SHA-256 hashes and exact
manifest bytes. It reads back the outputs, validates schemas/metadata and canonical data
integrity, checks manifest counts, and compares pose rows with the actual inference
results without repeating inference. Its summary includes detection counts per recording. Missing or ambiguous
detections remain explicit failed-detection rows; passing validation does not mean
every frame contains a usable pose, or that the form labels are clinically correct.

You can rerun verification independently using the original local inputs and
the exact editable manifest uploaded for that run:

```powershell
python -m a2.infra.scripts.verify_pipeline_s3 youtube --raw s3://RAW-BUCKET/uploads/RUN/youtube --cleaned s3://CLEANED-BUCKET/runs/RUN --local-source a2/data/sample-raw-data/youtube --manifest a2/data/sample-raw-data/manifests/youtube.json
```

Standalone verification checks source bytes and persisted output integrity; only
the combined runner also compares stored frames with its in-memory inference result.
It needs credentials available to PyArrow, as does the clinical verifier.
For processing previously uploaded inputs directly, see the
[pipeline CLI](../pipelines/README.md#extract-youtube-poses-with-mediapipe).

Credentials are obtained from the AWS CLI in memory, passed to Arrow through
process environment variables and restored on exit. No credentials are logged or
saved. The model stays local; each run uploads new copies of the selected raw
assets and leaves partial outputs if it fails. S3 storage/requests and applicable
download charges apply; there is no AWS compute charge for local inference.

This run exercises existing cached footage. To test a fresh YouTube download,
use the downloader commands in [the pipeline README](../pipelines/README.md);
downloading from YouTube is separate from copying cached videos into S3.

Verified development run on October 23, 2026:

- Run ID: `youtube-20261023T215533Z-177e062f`, region `us-east-2`.
- Used the same raw and cleaned dev buckets listed in the clinical run above.
- Three source videos plus sidecars (66,119,646 bytes) passed SHA-256 verification;
  the manifest also passed an exact byte comparison after S3 staging.
- Cleaned outputs: 4 recordings, 3,472 pose frames, 11 repetition annotations.
- Pose detected in all 3,472 frames: 630 in `-w4DXEG-E7M_01`, 2,056 in
  `6ZewaAumizY_01`, and 393 each in `ITv-_BkcrD0_front` and `ITv-_BkcrD0_side`.
- All S3 tables passed schema/metadata and canonical integrity checks; stored
  pose values matched inference results. All 22 YouTube unit tests passed.
- Front/side annotations include views of the same physical repetitions;
  annotation row counts do not represent unique movements across recordings.

## State, cost and recovery

Environment state uses the independent encrypted/versioned S3 backend with native
locking and distinct dev/prod keys. Commit .tf files, backend configuration,
release digest inputs, and provider lock files. State, migration safety files,
and saved plans remain Git-ignored. Bootstrap state remains local with a versioned
copy in the state bucket; OneDrive exclusions are separate from Git exclusions.
See [state and snapshot procedures](DEPLOYMENT.md).

S3 bills for stored data, requests and applicable transfer. Previous object
versions also consume storage. No automatic object expiry is configured.
See [S3 pricing](https://aws.amazon.com/s3/pricing/).
For the later observability increment, enable server access logging to a separate
encrypted log bucket, CloudTrail S3 data events, and CloudWatch request metrics;
review their additional charges before enabling them.

The independent recovery bucket now supports hash-verified snapshots of current
dev objects. Versioning alone does not survive bucket deletion. Part 5 still needs
a tested production backup/restore workflow before any deletion rehearsal.
For empty practice buckets only, review a destroy plan with
`terraform -chdir=a2/infra/envs/dev plan -destroy`.
Populated versioned buckets require deliberate handling of every version and
delete marker; this module never automatically erases their contents.

## References

- [S3 security best practices](https://docs.aws.amazon.com/AmazonS3/latest/userguide/security-best-practices.html)
- [Transport policy conditions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/amazon-s3-policy-keys.html)

