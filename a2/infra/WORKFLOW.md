# Running the data workflows

Four Standard Step Functions workflows run the existing Python pipelines on
Fargate. Each verifies its persisted outputs in a separate task, then records the
accepted attempt in S3. All four come from the same `modules/workflow` source and
worker image:

| State machine | Request `dataset` | Run IDs | Inputs | Pipeline |
|---|---|---|---|---|
| `movemint-<env>-pipeline` | `clinical`, `youtube`, `kinecal`, `kinecal_fallers` | any other | Uploaded raw sources | bronze → silver |
| `movemint-<env>-gold` | `gold` | `gold-*` | Accepted silver runs | silver → gold ([below](#silver-to-gold)) |
| `movemint-<env>-frontend` | `frontend` | `frontend-*` | Uploaded webcam session JSON | sessions → silver → session gold ([below](#frontend-sessions)) |
| `movemint-<env>-training` | `training` | `train-*` | An accepted gold run + uploaded config and baseline | train → evaluate → gate ([below](#model-training)) |

Each workflow can write only its own runs. `start` picks the state machine from the
request's `dataset`. It starts once per complete manifest, with no per-file S3
trigger. The client can disconnect after starting an execution. Runs are
started by hand because a run needs a complete, reviewed set of inputs; there is
no schedule or upload trigger.

```text
Complete version-pinned input manifest + run ID
  → Process (clinical, YouTube, gold, frontend or training)
  → Verify the persisted outputs in a separate task
  → Conditionally create runs/<run_id>/SUCCESS.json
```

## Deploy

Publish a workflow image and apply the environment as described in
[DEPLOYMENT.md](DEPLOYMENT.md). The workflow image packages the MediaPipe model
and pinned dependencies, so tasks never download a model or footage while running.

## Prepare and launch

The convenience CLI targets **dev** by default (`--environment prod` for prod) and
gets bucket names, region, and workflow ARN from that root's Terraform outputs. AWS CLI credentials are exported temporarily for the local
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

## Start from a batch already in S3

Upload the reviewed inputs once under `datasets/<source>/<batch>/` in the
environment's **raw** bucket, using the S3 console or your team's uploader.
Use a separate prefix for each reviewed revision. Preserve the expected layout:
UI-PRMD uses `Kinect/Positions/` and `Kinect/Angles/`. YouTube uses
`manifest.json`, videos and sidecars at the batch root.

```powershell
python -m a2.infra.scripts.workflow prepare clinical --s3-prefix datasets/ui_prmd/reviewed-v1 --run-id clinical-s3-001 --request-file a2/infra/.requests/clinical-s3.json
python -m a2.infra.scripts.workflow start --request-file a2/infra/.requests/clinical-s3.json --wait
```

Preparation checks the file set, reads the S3 objects to compute SHA-256, and
publishes a run manifest pinned to those object versions. Use a stable prefix
during preparation. The command streams the input bytes through the machine
running it and does not keep a local copy or re-upload the files. The worker
uses the pinned versions even when a newer version exists. The same prefix
can be used with a new run ID. Keep referenced versions for reproducibility.

## KINECAL from PhysioNet

```powershell
python -m a2.infra.scripts.workflow prepare kinecal --run-id kinecal-001 --request-file a2/infra/.requests/kinecal.json
python -m a2.infra.scripts.workflow start --request-file a2/infra/.requests/kinecal.json --wait
```

Preparation reads the public register and lists the STS-5 skeleton files, then
uploads only the register and inventory to S3. Fargate fetches the frames
directly from PhysioNet and verifies them against the pinned inventory. The
verify task checks the inventory against PhysioNet and independently rebuilds
the silver tables. Use `kinecal` for healthy adults and non-fallers and
`kinecal_fallers` for the two fall-history groups. Both accepted silver runs
can be supplied to gold with `--silver-runs`. You can also point
`--s3-prefix` at a previously uploaded batch containing `register.csv` and
`inventory.json`. In these runs, raw frames come from PhysioNet and are staged
only for the task. KINECAL labels retain their `assumed_normal` provenance.

## Silver to gold

`movemint-<env>-gold` builds the gold tables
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
You must choose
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

## Frontend sessions

`movemint-<env>-frontend` runs [`a2.pipelines.frontend`](../pipelines/README.md) on
landed webcam sessions: the landmark JSON the browser posts, never video. It builds
silver and then inference-ready session gold (`session_calibrations`,
`session_rep_features`, `rep_baselines`). Sessions are unlabeled; nothing here trains.
Runs are batches started by hand, like the others. The in-browser feedback does not
wait for them.

```text
Landed <participant_id>/<session_id>.json files [+ previous accepted frontend run]
  → Stage pinned sessions, run silver then session gold, upload the six tables
  → Verify: recompute both from the same pinned inputs and timestamp; tables must match exactly
  → Conditionally create runs/<frontend-run_id>/SUCCESS.json
```

```sh
# First run: build every person's baseline from these sessions.
python -m a2.infra.scripts.workflow prepare frontend --run-id frontend-example-001 --source-dir a2/data/frontend/landing --fresh-baselines --request-file a2/infra/.requests/frontend.json
# Later runs: keep each person's complete baseline from the last accepted run.
python -m a2.infra.scripts.workflow prepare frontend --run-id frontend-example-002 --source-dir NEW-LANDING-DIR --previous-run frontend-example-001 --request-file a2/infra/.requests/frontend-2.json
python -m a2.infra.scripts.workflow start --request-file a2/infra/.requests/frontend.json --wait
```

`--source-dir` defaults to `FRONTEND_LANDING_URI`. Preparation checks every file
before uploading: it must be a valid payload stored at
`<participant_id>/<session_id>.json` with matching IDs. You must choose
`--previous-run` or `--fresh-baselines`. A baseline is a person's first
`N_CALIBRATION_REPS` usable reps, so silently rebuilding it from later sessions would
change what their reps are compared against. Outputs land in
`runs/<frontend-run_id>/attempts/<uuid>/frontend/`, all six tables in one folder.
Verification also requires one silver recording per landed session, and every
complete previous baseline unchanged.

## Model training

`movemint-<env>-training` runs [`a2.models.train`](../models/README.md) on an accepted
gold run, saves the selected model, evaluates it with `a2.models.eval` against the
frozen baseline, and records the gate. A run whose gate fails still succeeds: its
model card says `rejected`, and `SUCCESS.json` records why.

```text
Accepted gold SUCCESS.json + uploaded experiment config, YouTube manifest and frozen baseline
  → Train, save the selected model, evaluate it against the baseline, record the gate
  → Verify: predictions vs gold and split roles, model reload, recomputed evaluation and gate
  → Conditionally create runs/<train-run_id>/SUCCESS.json
```

```sh
python -m a2.infra.scripts.workflow prepare training --run-id train-example-001 --gold-run gold-example-001 --experiment a2/models/configs/senior_pooled_v1.json --request-file a2/infra/.requests/training.json
python -m a2.infra.scripts.workflow start --request-file a2/infra/.requests/training.json --wait
```

Preparation uploads these and pins each one:

- the experiment config (required; there is no implicit default);
- the YouTube annotation manifest (`--manifest`, default the curated one), which marks
  AI-generated videos. Without it, training would silently treat no one as AI-generated;
- the frozen baseline: its predictions (`--baseline-predictions`, default the eval
  module's baseline), its training report, and the two gold tables it was scored on.

`--seed` (490) and `--n-bootstrap` (1000) control the evaluation. Outputs land in
`runs/<train-run_id>/attempts/<uuid>/training/`:

```text
predictions.parquet  report.json  report.md  eval.json  eval.md
model.joblib  model_card.json  export.json (logreg and rules_v1 only)
```

Verification does **not** retrain, because multithreaded LightGBM is not guaranteed
to be bit-identical. Instead it checks that:

- every prediction is a usable rep of the pinned gold run;
- test predictions belong to test participants and CV predictions to train_pool ones;
- the model reloads and matches its card;
- the report, card, evaluation and export agree;
- the evaluation and gate, which are deterministic, recompute exactly from the stored predictions.

The git registry (`a2/models/registry/`, `LATEST`) is not changed. In the cloud, an
accepted training run's `SUCCESS.json`, with `summary.status = "registered"`, is the
registry entry. To use that model in the app, copy its `model.joblib`,
`model_card.json` and `export.json` into the git registry deliberately.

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

Workflow history is in Step Functions. The silver workflow's worker logs are in
`/movemint/<env>/workflow-worker` and its state machine logs in `/movemint/<env>/workflow`.
The others use `/movemint/<env>/<gold|frontend|training>-worker` and
`/movemint/<env>/<gold|frontend|training>`. Execution payload logging is disabled. Failed,
timed-out, and aborted executions email the environment's `alert_emails`. Inspect task
failures and the preserved attempt receipts before rerunning. Do not overwrite
inputs or reuse a logical run ID for another manifest.

Each state machine has three task definitions. All share the digest-pinned image, with a read-only root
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
python -m unittest a2.infra.tests.test_workflow a2.infra.tests.test_gold_workflow a2.infra.tests.test_frontend_workflow a2.infra.tests.test_training_workflow a2.pipelines.tests.test_gold_pipeline a2.pipelines.tests.test_frontend a2.infra.tests.test_s3_runtime a2.pipelines.tests.test_local_runner a2.pipelines.tests.test_ui_prmd a2.pipelines.tests.test_dataset_mapper a2.pipelines.tests.test_youtube a2.pipelines.tests.test_youtube_pose -q
terraform -chdir=a2/infra/modules/workflow test
```
