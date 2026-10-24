# Manual clinical and YouTube workflow

The Standard Step Functions workflow runs the existing Python pipelines on
Fargate, verifies their persisted outputs in a separate task, then records the
accepted attempt in S3. It starts once per complete manifest, with no per-file S3
trigger. The client can disconnect after starting an execution.

Dev's verified cloud executions and pinned output hashes are recorded in
[step 3 evidence](evidence/step3.json). Clinical produced 200 recordings, 18,808
pose frames, and 200 annotations; the separate three-video YouTube smoke manifest
produced 4 recordings, 3,472 pose frames, and 11 annotations. Both workflows
published success records. Prod is configured and planned, and has not been deployed.

```text
Complete version-pinned input manifest + run ID
  → Process clinical or YouTube sources
  → Verify source bytes and canonical Parquet tables
  → Conditionally create runs/<run_id>/SUCCESS.json
```

## Deploy

Run commands from the repository root in the project Python environment. Docker's
Linux engine must already be running; publishing does not start Docker Desktop.
The local `a2/models/pose_landmarker_full.task` must already exist; see
[model setup](../pipelines/README.md#extract-youtube-poses-with-mediapipe) in the pipeline guide.

```powershell
python -m pip install -r requirements.txt -r requirements-pose.txt
python -m a2.infra.scripts.publish_clinical --target workflow
terraform -chdir=a2/infra/envs/dev plan "-out=workflow.tfplan"
terraform -chdir=a2/infra/envs/dev apply workflow.tfplan
terraform -chdir=a2/infra/envs/dev output -json workflow
```

The publisher supports both the original clinical image and the new workflow
image. The workflow image packages the MediaPipe model and pinned Python
dependencies; it does not download a model or YouTube footage during execution.
Before pushing, the publisher runs real native CPU inference on a blank image
with a read-only root filesystem and non-root writable scratch volume.
Dev and prod use the same `modules/workflow` source. Setting `workflow_image` to
an immutable ECR digest enables it in either environment. Promote the tested
`workflow.auto.tfvars` to prod and review its separate plan before deployment.
Let active executions finish before changing a deployed image: the release
updates task revisions and the orchestration role's permitted task definitions.

## Prepare and launch

The convenience CLI targets **dev** and gets bucket names, region, and workflow
ARN from Terraform. AWS CLI credentials are exported temporarily for the local
SDK, restored afterward, and never sent to Fargate.

```powershell
python -m a2.infra.scripts.workflow prepare clinical --run-id clinical-example-001 --request-file a2/infra/.requests/clinical.json
python -m a2.infra.scripts.workflow start --request-file a2/infra/.requests/clinical.json
python -m a2.infra.scripts.workflow status <execution-arn>
```

Add `--wait` to `start` to poll until completion; terminal failures exit nonzero.
The execution ARN prints immediately. Local request files are Git-ignored.
Choose a new run ID for new inputs, changed annotations, or a new processing release.

For YouTube, first cache **every** video/sidecar listed in your annotation
manifest, using the downloader in [the pipeline guide](../pipelines/README.md).
Then prepare the complete input set:

```powershell
python -m a2.infra.scripts.workflow prepare youtube --run-id youtube-example-001 --manifest a2/data/sample-raw-data/manifests/youtube.json --source-dir a2/data/sample-raw-data/youtube --request-file a2/infra/.requests/youtube.json
python -m a2.infra.scripts.workflow start --request-file a2/infra/.requests/youtube.json --wait
```

Both datasets accept `--source-dir`; YouTube also accepts `--manifest`. Omit
these options to use the existing sample defaults. Clinical currently supports
segmented UI-PRMD sit-to-stand Kinect inputs, centimetres, 30 Hz. All CLI paths in
these examples are relative to the repository root. The clinical selector
includes only paired `Kinect/Positions/m05_*.txt` and `Kinect/Angles/m05_*.txt`
sources; canonical validation rejects incomplete pairs.

Preparation uploads sources to `raw/uploads/<run_id>/sources/`, with conditional
first writes and S3 SHA-256 checksums. It records each source's relative path,
version ID, size, and SHA-256. It uploads `request.json` **last**, after every
source succeeds, then saves a small local run request:

```json
{
  "run_id": "clinical-example-001",
  "dataset": "clinical",
  "manifest_uri": "s3://<raw-bucket>/uploads/clinical-example-001/request.json",
  "manifest_version": "<S3-version-id>",
  "manifest_sha256": "<64-lowercase-hex-characters>"
}
```

No execution starts during preparation. A partial upload produces no request
manifest; use a new run ID after an interrupted preparation. Source files must
remain unchanged while uploading. A custom uploader can implement the same
versioned manifest contract and manually invoke Step Functions with this JSON.
The worker checks environment/run ownership, manifest identity/hash, safe unique
paths, versions, sizes, and source hashes before processing. YouTube requests
also pin the packaged model hash. A source mismatch or extra clinical source in
the uploaded prefix causes verification to fail.

## Attempts and publication

Each execution allows **two full attempts** (the initial attempt plus one retry).
Before every attempt, Step Functions creates a fresh UUID:

```text
cleaned/runs/<run_id>/attempts/<uuid>/
  ui_prmd/ or youtube/       # three canonical Parquet tables
  inference_pose_frames.parquet   # YouTube inference reference only
  processed.json            # output versions/hashes and request identity
  verified.json             # verification result, versions/hashes, summary
cleaned/runs/<run_id>/SUCCESS.json
```

A stage that crashes, times out, or hits an AWS error causes the next **whole**
attempt to use a new UUID. A stage that rejects its input (an invalid request,
a manifest or source hash/version mismatch, a missing pinned object version, or
a `run_id` already accepted for a different request) exits with code 2, and the
execution fails immediately as `InvalidRunInput` without a retry, because a
fresh attempt would read the same input. Tasks have no automatic retries against an
existing output prefix. Processing/verification have 20-minute task timeouts;
publication has 10 minutes, including Fargate startup. The execution has a
two-hour timeout. Exhausted attempts fail the execution and preserve partial
outputs for inspection. There is no automatic cleanup or overwrite of
current objects. Bucket lifecycle rules abort multipart uploads unfinished
after 7 days and, in the cleaned bucket only, remove superseded or deleted
object versions after 90 days.

Manual reruns use a unique execution name with the same logical run ID/request.
Step Functions redrive may first revisit a partially written prefix: existing
writers refuse it and the failure route allocates a new UUID if an attempt
remains. Prefer a new execution for recovery after attempts are exhausted.
An execution may fail after a successful conditional write whose response was
lost; inspect `SUCCESS.json` to determine whether an attempt was accepted.

The verifier stages the pinned input versions again and uses the shared
`verify_pipeline_s3` implementation. Clinical verification independently maps
the inputs and compares all three tables, including metadata. YouTube verifies
source hashes, annotations, schemas, integrity, durable video references, and
persisted poses against the saved inference result. This checks data integrity;
it does not establish clinical validity of labels or model predictions.
The existing verifier also checks current raw bytes, so replacing a source's
current version during a run fails verification even when its pinned version
remains available.

Only the publication role can create `SUCCESS.json`, after reading a verified
report for that exact request/attempt. The bucket requires `If-None-Match: *`:
the first verified attempt wins. Duplicate executions for the same request retain
that accepted attempt; a different request using the same run ID fails. Consumers
must read the success record and use its accepted output URI and object version
IDs. Never infer success by listing attempt directories or reading the newest
Parquet files. The record includes all table hashes/sizes, the verification-report
version, the request-manifest version/hash, and the container image digest.

## Operations

Workflow history is in Step Functions; worker logs are in
`/movemint/dev/workflow-worker`. The workflow log group is
`/movemint/dev/workflow`, with execution payload logging disabled. Inspect task
failures and the preserved attempt receipts before rerunning. Do not overwrite
inputs or reuse a logical run ID for another manifest.

Three task definitions share the digest-pinned image, using 1 vCPU/4 GiB, a
read-only root filesystem, UID 10001, and writable ephemeral `/tmp`. They use the
existing HTTPS-only task network and S3 gateway endpoint, with no inbound rules.
Task-role credentials come from ECS. See [permissions](modules/workflow/IAM.md).

Each attempt incurs three task startups when successful, plus Fargate runtime,
temporary public IPv4, Step Functions transitions, logs, and S3 requests/storage.
Retries repeat processing and verification; retained attempts and old object
versions consume storage. There is no always-running worker, schedule, S3 upload
trigger, database, or web application in this workflow.

Run contract and pipeline regression tests with:

```powershell
python -m unittest a2.infra.tests.test_workflow a2.infra.tests.test_s3_runners a2.pipelines.tests.test_local_runner a2.pipelines.tests.test_ui_prmd a2.pipelines.tests.test_dataset_mapper a2.pipelines.tests.test_youtube a2.pipelines.tests.test_youtube_pose -q
```
