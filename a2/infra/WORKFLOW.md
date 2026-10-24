# Running the clinical, YouTube and gold workflows

The Standard Step Functions workflow runs the existing Python pipelines on
Fargate, verifies their persisted outputs in a separate task, then records the
accepted attempt in S3. It starts once per complete manifest, with no per-file S3
trigger. The client can disconnect after starting an execution. Runs are
started by hand because a run needs a complete, reviewed set of inputs; there is
no schedule or upload trigger.

```text
Complete version-pinned input manifest + run ID
  → Process clinical or YouTube sources
  → Verify source bytes and canonical Parquet tables
  → Conditionally create runs/<run_id>/SUCCESS.json
```

## Deploy

Publish a workflow image and apply the environment as described in
[DEPLOYMENT.md](DEPLOYMENT.md). The workflow image packages the MediaPipe model
and pinned dependencies, so tasks never download a model or footage while running.

## Prepare and launch

The convenience CLI targets **dev** and gets bucket names, region, and workflow
ARN from Terraform. AWS CLI credentials are exported temporarily for the local
SDK, restored afterward, and never sent to Fargate.

```sh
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

```sh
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

## Silver to gold

A second state machine, `movemint-<env>-gold`, builds the gold tables
(`rep_features`, `rep_baselines`, `participant_splits`) from **accepted** silver
runs. It uses the same `modules/workflow` source, worker image, attempt/retry rules
and publication role design as the silver workflow, so nothing is uploaded from
your machine except a small request manifest.

```text
Accepted silver SUCCESS.json versions (one clinical + one YouTube run) [+ previous accepted gold run]
  → Stage pinned silver tables, run a2.pipelines.gold, upload the three tables
  → Verify: recompute gold from the same pinned inputs and timestamp; tables must match exactly
  → Conditionally create runs/<gold-run_id>/SUCCESS.json
```

Gold run IDs must start with `gold-`, and only gold run IDs may. The gold roles can
write only `runs/gold-*/attempts/*` and `runs/gold-*/SUCCESS.json`. Run silver first,
then name its accepted run IDs:

```sh
# First gold run: draw the participant split once.
python -m a2.infra.scripts.workflow prepare gold --run-id gold-example-001 --silver-runs clinical-example-001 youtube-example-001 --fresh-split --request-file a2/infra/.requests/gold.json
# Every later run: carry the split roles forward from the last accepted gold run.
python -m a2.infra.scripts.workflow prepare gold --run-id gold-example-002 --silver-runs clinical-example-002 youtube-example-001 --previous-run gold-example-001 --request-file a2/infra/.requests/gold-2.json
python -m a2.infra.scripts.workflow start --request-file a2/infra/.requests/gold.json --wait
```

Preparation reads each named `SUCCESS.json`, refuses runs that are not accepted, and
pins its version, size and SHA-256 in `uploads/<run_id>/request.json` (written once).
`start` picks the gold state machine from the request's `dataset`. You must choose
`--previous-run` or `--fresh-split`. The cloud has no mutable `LATEST` pointer, so an
omitted flag cannot silently redraw the test set. `--seed` and `--n-test` default to
`GoldConfig` (490 and 2).

At most one accepted run per silver dataset (`ui_prmd`, `youtube`) is allowed per
gold run. The worker checks that every input record is still the pinned version and
names its own accepted attempt, then downloads and hash-checks every table. Gold runs
on a local copy; paths are relative so `gold_run_id` is reproducible. The three tables
are uploaded with `If-None-Match: *`:

```text
cleaned/runs/<gold-run_id>/attempts/<uuid>/
  gold/rep_features.parquet, rep_baselines.parquet, participant_splits.parquet
  processed.json   # inputs, gold_run_id, generated_at, output versions/hashes
  verified.json    # plus per-dataset rep/usable/correct counts and split roles
```

Verification restages the pinned inputs and reruns gold with the receipt's timestamp
and previous split. It requires table- and metadata-level equality with the uploaded
versions, one feature row for every segmented silver rep, and unchanged rows for every
previously split participant. Unsegmented silver datasets are skipped by gold itself.
Model training (`a2.models.train`) is not part of this workflow.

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
existing output prefix. By default processing and verification have
20-minute task timeouts and publication 10 minutes, including Fargate startup;
the execution has a two-hour timeout. Exhausted attempts fail the execution and preserve partial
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

Workflow history is in Step Functions. Worker logs are in
`/movemint/<env>/workflow-worker`, and state machine logs in
`/movemint/<env>/workflow`, with execution payload logging disabled. Failed,
timed-out, and aborted executions email the environment's `alert_emails`. Inspect task
failures and the preserved attempt receipts before rerunning. Do not overwrite
inputs or reuse a logical run ID for another manifest.

Three task definitions share the digest-pinned image, with a read-only root
filesystem, UID 10001, and writable ephemeral `/tmp`. Size and timeouts default to
1 vCPU, 4 GiB, and 20/20/10 minutes per stage, and are variables of the workflow module. They use the
existing HTTPS-only task network and S3 gateway endpoint, with no inbound rules.
Task-role credentials come from ECS. See [permissions](modules/workflow/IAM.md).

Each attempt incurs three task startups when successful, plus Fargate runtime,
temporary public IPv4, Step Functions transitions, logs, and S3 requests/storage.
Retries repeat processing and verification; retained attempts and old object
versions consume storage. There is no always-running worker, schedule, S3 upload
trigger, database, or web application in this workflow.

Run the workflow contract tests together with the pipeline tests it depends on:

```sh
python -m unittest a2.infra.tests.test_workflow a2.infra.tests.test_gold_workflow a2.pipelines.tests.test_gold_pipeline a2.infra.tests.test_s3_runners a2.pipelines.tests.test_local_runner a2.pipelines.tests.test_ui_prmd a2.pipelines.tests.test_dataset_mapper a2.pipelines.tests.test_youtube a2.pipelines.tests.test_youtube_pose -q
terraform -chdir=a2/infra/modules/workflow test
```
