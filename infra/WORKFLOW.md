# Running the data workflows

Standard Step Functions workflows run the Python pipelines on
Fargate. Each verifies its persisted outputs in a separate task, then records the
accepted attempt in S3. They come from the same `modules/workflow` source and
worker image:

| State machine | Request `dataset` | Run IDs | Inputs | Pipeline |
|---|---|---|---|---|
| `movemint-<env>-pipeline` | `clinical`, `youtube`, `kinecal`, `kinecal_fallers`, `rehab24`, and the new-exercise sources (`shoulder_abduction`, `standing_straight_leg_raise`, `single_leg_balance`, `tandem_stance`, `semi_tandem_stance`; [below](#new-exercise-ingestion-status)) | any other | Uploaded raw sources | bronze → silver |
| `movemint-<env>-gold` | `gold` | `gold-*` | Accepted silver runs | silver → gold ([below](#silver-to-gold)) |
| `movemint-<env>-frontend` | `frontend` | `frontend-*` | Uploaded webcam session JSON | sessions → silver → session gold ([below](#frontend-sessions)) |
| `movemint-<env>-training` | `training` | `train-*` | An accepted gold or exercise gold run + uploaded config and baseline | train → evaluate → gate ([below](#model-training)) |
| `movemint-<env>-exercise_gold` | `exercise_gold` | `exercise-gold-*` | Accepted new-exercise silver runs | silver → movement measurement gold ([below](#new-exercise-ingestion-status)) |
| `movemint-<env>-chain` | (chain request) | `chain-*` | One pinned chain request | starts silver, gold and training in order ([below](#one-command-silver--gold--training-in-the-cloud)) |

Each workflow can write only its own runs. `start` picks the state machine from the
request's `dataset`. It starts once per complete manifest, with no per-file S3
trigger. The client can disconnect after starting an execution. Runs are
started by hand because a run needs a complete, reviewed set of inputs; there is
no schedule or upload trigger.

```text
Complete version-pinned input manifest + run ID
  → Process (silver, gold, exercise gold, frontend or training)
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
python -m infra.scripts.workflow prepare clinical --run-id clinical-example-001 --request-file infra/.requests/clinical.json
python -m infra.scripts.workflow start --request-file infra/.requests/clinical.json
python -m infra.scripts.workflow status <execution-arn>
```

Add `--wait` to `start` to poll until completion; terminal failures exit nonzero.
The execution ARN prints immediately. Local request files are Git-ignored.
Choose a new run ID for new inputs, changed annotations, or a new processing release.

For YouTube, first cache **every** video/sidecar listed in your annotation
manifest, using the downloader in [the pipeline guide](../data_pipeline/README.md).
Then prepare the complete input set:

```sh
python -m infra.scripts.workflow prepare youtube --run-id youtube-example-001 --manifest data_pipeline/manifests/youtube.json --source-dir data/sample-raw-data/youtube --request-file infra/.requests/youtube.json
python -m infra.scripts.workflow start --request-file infra/.requests/youtube.json --wait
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
manifest; rerunning the same preparation reuses the files already uploaded, while
different content under the same run ID is refused (use a new run ID). Source files must
remain unchanged while uploading. A custom uploader can implement the same
versioned manifest contract and manually invoke Step Functions with this JSON.
The worker checks environment/run ownership, manifest identity/hash, safe unique
paths, versions, sizes, and source hashes before processing. YouTube requests
also pin the packaged model hash. Workers read only the pinned files.

## Start from a batch already in S3

Copy a reviewed source set once under `datasets/<source>/<batch>/` in the
environment's **raw** bucket; use a new prefix for each reviewed revision. `seed`
uploads with a SHA-256 checksum and never overwrites; rerunning it reuses the copy.

```powershell
python -m infra.scripts.workflow seed clinical --s3-prefix datasets/ui_prmd/v1
python -m infra.scripts.workflow prepare clinical --s3-prefix datasets/ui_prmd/v1 --run-id clinical-s3-001 --request-file infra/.requests/clinical-s3.json
```

In a chain, `run --sources clinical … --s3-sources clinical=datasets/ui_prmd/v1` does the
same.

YouTube media isn't in git, and YouTube blocks downloads from AWS. New clips are downloaded on
a laptop with the existing downloader, then seeded; videos already uploaded by an accepted run
are copied inside S3 instead, with nothing passing through the laptop:

```powershell
python -m data_pipeline.youtube --manifest data_pipeline/manifests/youtube.json
python -m infra.scripts.workflow seed youtube --s3-prefix datasets/youtube/v2
python -m infra.scripts.workflow seed youtube --s3-prefix datasets/youtube/v1 --from-run youtube-20261024-infra
```

Each seed writes `<prefix>.seed.json`: the source, the git commit (or none, for media), each
video's URL, and every file's pinned version and SHA-256. Preparation checks the file set and pins each object's current version and the
SHA-256 S3 stored at upload, so nothing is downloaded. Objects uploaded another way
(console, other tools) without a SHA-256 checksum are hashed instead, which streams them
through the machine. The worker uses the pinned versions even when a newer version exists.
UI-PRMD keeps its `Kinect/Positions/` and `Kinect/Angles/` layout; YouTube uses
`manifest.json`, videos and sidecars at the batch root.

## KINECAL from PhysioNet

```powershell
python -m infra.scripts.workflow prepare kinecal --run-id kinecal-001 --request-file infra/.requests/kinecal.json
python -m infra.scripts.workflow start --request-file infra/.requests/kinecal.json --wait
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
(`rep_features`, `rep_baselines`, `participant_splits`), the movement sidecar
(`movement_features`) and, with `--synthetic`, the synthetic faults kinecal-v4 fits
(`synthetic_train_pool`, from train-pool reps) from **accepted** silver runs. It uses the same `modules/workflow` source, worker image, attempt/retry rules
and publication role design as the silver workflow, so nothing is uploaded from
your machine except a small request manifest.

```text
Accepted silver SUCCESS.json versions (one run per dataset: UI-PRMD, YouTube, KINECAL) [+ previous accepted gold run]
  → Stage pinned silver tables, run data_pipeline.gold, upload the gold tables
  → Verify: recompute gold from the same pinned inputs and timestamp; tables must match exactly
  → Conditionally create runs/<gold-run_id>/SUCCESS.json
```

Gold run IDs must start with `gold-`, and only gold run IDs may. The gold roles can
write only `runs/gold-*/attempts/*` and `runs/gold-*/SUCCESS.json`. Run silver first,
then name its accepted run IDs:

```sh
# First gold run: draw the participant split once.
python -m infra.scripts.workflow prepare gold --run-id gold-example-001 --silver-runs clinical-example-001 youtube-example-001 --fresh-split --request-file infra/.requests/gold.json
# Every later run: carry the split roles forward from the last accepted gold run.
python -m infra.scripts.workflow prepare gold --run-id gold-example-002 --silver-runs clinical-example-002 youtube-example-001 --previous-run gold-example-001 --request-file infra/.requests/gold-2.json
python -m infra.scripts.workflow start --request-file infra/.requests/gold.json --wait
```

Preparation reads each named `SUCCESS.json`, refuses runs that are not accepted, and
pins its version, size and SHA-256 in `uploads/<run_id>/request.json` (written once).
You must choose
`--previous-run` or `--fresh-split`. The cloud has no mutable `LATEST` pointer, so an
omitted flag cannot silently redraw the test set. `--seed` and `--n-test` default to
`GoldConfig` (490 and 2). `--synthetic` uses `TRAIN_POOL_DEFAULTS` in
`data_pipeline/synthetic.py` and also pins the YouTube manifest (`--manifest`), so people
from AI-generated videos are never perturbed. `workflow run` adds it when the recipe fits
synthetic faults.

At most one accepted run per silver dataset (`ui_prmd`, `youtube`, `kinecal`, …) is allowed per
gold run. The worker checks that every input record is still the pinned version and
names its own accepted attempt, then downloads and hash-checks every table. Gold runs
on a local copy; paths are relative so `gold_run_id` is reproducible. The three tables
are uploaded with `If-None-Match: *`:

```text
cleaned/runs/<gold-run_id>/attempts/<uuid>/
  gold/rep_features.parquet, rep_baselines.parquet, participant_splits.parquet,
       movement_features.parquet, [synthetic_train_pool.parquet]
  processed.json   # inputs, gold_run_id, generated_at, output versions/hashes
  verified.json    # plus per-dataset rep/usable/correct counts and split roles
```

Verification restages the pinned inputs and reruns gold with the receipt's timestamp
and previous split. It requires table- and metadata-level equality with the uploaded
versions, one feature row for every segmented silver rep, and unchanged rows for every
previously split participant. Unsegmented silver datasets are skipped by gold itself.

## Frontend sessions

`movemint-<env>-frontend` runs [`data_pipeline.frontend`](../data_pipeline/README.md) on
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
python -m infra.scripts.workflow prepare frontend --run-id frontend-example-001 --source-dir data/frontend/landing --fresh-baselines --request-file infra/.requests/frontend.json
# Later runs: keep each person's complete baseline from the last accepted run.
python -m infra.scripts.workflow prepare frontend --run-id frontend-example-002 --source-dir NEW-LANDING-DIR --previous-run frontend-example-001 --request-file infra/.requests/frontend-2.json
python -m infra.scripts.workflow start --request-file infra/.requests/frontend.json --wait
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

`movemint-<env>-training` trains [form-analysis-model](../form-analysis-model/README.md)
(the app's model) on an accepted gold run. With no options it builds the app's kinecal-v4 recipe.

```sh
python -m infra.scripts.workflow prepare training --run-id train-example-002 --gold-run gold-example-001 --baseline-run train-example-001 --request-file infra/.requests/training.json
python -m infra.scripts.workflow start --request-file infra/.requests/training.json --wait
```

The request pins the gold run, the YouTube manifest (`--manifest`; marks AI-generated
videos) and the recipe. Recipe options, defaulting to `DEFAULT_RECIPE`: `--train-sources`,
`--selection-source`, `--[no-]fit-assumed-normal`, `--model` (`logistic`, `boosted_trees`,
`auto`), `--seed`, `--feature-set` (`form_stance_arm`, `form`, `movement`), `--synthetic-weight`
or `--no-synthetic`. Every set but `form` needs the gold run's `movement_features`, and synthetic
faults need its `synthetic_train_pool`; gold runs from before these tables are refused, so build
a new gold run. `--exercise` defaults to `sit_to_stand`; for `shoulder_abduction` and
`side_leg_raise` see [below](#shoulder-abduction-and-side-leg-raise-cloud-training). Outputs land in
`runs/<train-run_id>/attempts/<uuid>/training/`:

```text
model.joblib  report.json  report.md  test.csv  example-input.json  cv-<model>.csv  [cohort-checks.csv]
```

Verification retrains from the same inputs and requires identical outputs (except the
report's `created_at` and staging path), checks that the report names the pinned gold
tables and manifest, and that the model assesses its example input. The A2 model ladder
(`a2.models.train`, tag `a2-final`) no longer runs in the cloud.

**Gate.** `--baseline-run` pins an accepted training run as the frozen baseline (`--no-baseline`
only for the first model). For every source the baseline tested, the candidate's held-out false
alarm, incorrect-detection and assumed-normal flag rates may not be worse by more than
`--gate-tolerance` (0.05). A failed gate still succeeds: `SUCCESS.json` records
`summary.status = "rejected"` and the reasons. Verify recomputes the gate.

## One command: silver → gold → training in the cloud

```sh
python -m infra.scripts.workflow run --name sts-002 --sources kinecal kinecal_fallers --silver-runs clinical-001 youtube-001 --previous-gold gold-sts-001 --baseline-run train-sts-001 --no-wait
```

The laptop prepares each source's silver request (`sts-002-<dataset>`) and uploads one pinned
chain request (`uploads/chain-sts-002/request.json`). `movemint-<env>-chain` then runs the rest
in AWS: the silver workflows in parallel, then a prepare task writes `gold-sts-002`'s request
over those plus `--silver-runs`, then gold, then `train-sts-002` (recipe options as for
`prepare training`). With `--no-wait` the command returns once the chain starts; without it,
it prints progress and worker logs until the chain ends.

Rerun the same command to resume: accepted runs are skipped, a running chain is attached to,
and saved silver requests in `infra/.requests/<raw bucket>/` are reused. Changing options under the
same `--name` is refused; use a new name. Chain failures are emailed like workflow failures.

Why a parent state machine rather than EventBridge rules on `SUCCESS.json`: a rule can react
to "silver accepted", but choosing the next run's inputs (which silver runs, previous gold,
baseline) needs extra compute and stored state. The parent keeps one execution per chain,
with built-in retries, timeouts and a visible history.

## Promote a model to the app

```sh
python -m infra.scripts.workflow promote train-sts-002 --name cloud-sts-002
```

Copies a **registered** training run (gate passed) into `form-analysis-model/artifacts/<name>/`:
the same files `train.py` writes, each checked against the run's pinned checksum, plus
`cloud-run.json` (run ID, pinned `SUCCESS.json`, image, gold run, baseline, gate). Rejected
runs and existing folders are refused. Commit the folder; the app keeps loading models from git.

## New exercise ingestion status

KINECAL eyes-open single-leg, tandem and semi-tandem balance trials, UI-PRMD
standing straight-leg raises (`m06`) and UI-PRMD shoulder abduction (`m07`) have cloud silver workflows and a separate
measurement gold workflow. The existing sit-to-stand gold and training contracts
remain separate.

```powershell
# Persist actual selected skeleton bytes in the dev raw bucket, once per batch.
python -m infra.scripts.exercise_data --batch mobility-20261128-v1
# Run one silver workflow per exercise in AWS, then measurement gold; no training is started.
python -m infra.scripts.exercise_run --batch mobility-20261128-v1
# Only some exercises (here a new one): gold covers just those, under its own run ID
# (exercise-gold-<batch>-<exercises>), so an accepted all-exercise gold is never reused.
python -m infra.scripts.exercise_data --batch mobility-20261129-v1 --exercise shoulder_abduction
python -m infra.scripts.exercise_run --batch mobility-20261129-v1 --exercise shoulder_abduction
```

`exercise_data` downloads the three KINECAL movement sets from PhysioNet, checks
every frame against its listed size and MD5 ETag, and archives the original frames,
register and inventory per exercise. All four register cohorts are included.
For UI-PRMD it uses the already-downloaded segmented Kinect export at
`data/sample-raw-data/UI-PRMD/Segmented` (override with `--ui-prmd-root`), selecting
only the exercise's paired positions/angles (`m06` or `m07`). Its centimetre scale is checked from median
bone lengths and recorded explicitly; the unit must not be assumed from the paper.

Bronze batches are `raw/datasets/<exercise>/<batch>/source.zip` and `source.json`,
with a sibling `<batch>.seed.json` provenance record. S3 versions and SHA-256 hashes
are pinned. Existing seeds are reused; changed sources require a new batch.
Source archives stay in bronze, so Fargate does not revisit the public provider.
The local cache is ignored by Git.

The silver process task reads the pinned archive, maps canonical metre-valued
MediaPipe-compatible world coordinates and preserves sensor-frame hip offsets.
The verify task stages the same pinned bronze and independently recomputes all
three silver tables, including metadata. Selected sources contain only the requested
movement; unsafe archive paths, duplicate members and oversized archives are refused.

Gold writes `movement_features.parquet`, `balance_trials.parquet`, `participant_splits.parquet`
and `feature_dictionary.parquet` under the accepted attempt's `exercise_gold/` folder.
`movement_features` has one row per supplied rep (UI-PRMD, REHAB24), preserving its
correctness label; `balance_trials` has one per complete KINECAL balance recording, with
no rep index or label. Runs before `exercise_v5` kept the trials in `movement_features`.
Recording duration is not a successful hold duration. Features describe bilateral
internal shoulder-hip-knee and hip-knee-ankle angles, ROM, trunk lean relative to
camera vertical, relative ankle height and sensor-frame pelvis sway. Sway uses
the preserved hip offsets and never bridges missing/nonadjacent frames. These
are unfiltered descriptive measurements, not calibrated clinical scores.
Rows with under 80% required-joint coverage, less than 500 ms duration or implausible
metric bone lengths are retained with an exclusion reason. Missing features remain null.
Do not treat excluded rows as model-ready examples.

Participant roles use the same `shared.splits.assign_splits` algorithm as sit-to-stand,
separately per exercise: a seeded draw of two test people per mixed-label dataset
(`--n-test` overrides this), with one LOSO `cv_fold` per training-pool person and no
fold for test people. All camera views of a person stay together within an exercise.
The shared single-class policy also applies: evaluation-only by default, with the
existing KINECAL fraction exception. A mixed-label dataset too small to retain a
held-out person is rejected. Splits are keyed by `(exercise_id, participant_id)`.
Use `--previous-run <accepted-exercise-gold-run>` to preserve roles, folds and
timestamps; only new participants are assigned. `exercise_seeded_split_v2` requires
an explicit `--fresh-split` when migrating from old hash splits; old artifacts and
their metrics are not rewritten. The trainer uses only train-pool people in CV.
Gold verification recomputes tables and checks complete source
window coverage before publishing `SUCCESS.json`. The gold receipt pins every
accepted silver record it read. Local request/execution reports are under `infra/.requests/`.

The existing cloud route is implemented in these files:

| Stage | Implementation and data movement |
|---|---|
| UI-PRMD upload | `scripts/workflow.py` selects paired segmented `m05` files; `seed clinical` uploads them once to raw `datasets/<source>/<batch>/`. Later preparation pins their S3 versions and checksums. |
| KINECAL download | `prepare_kinecal` uploads only `register.csv` and `inventory.json` to raw `uploads/<run_id>/sources/`. `worker/kinecal_worker.py` fetches the inventory's STS-5 frames from PhysioNet into Fargate temporary storage, checks size/MD5, and builds silver. Raw skeleton frames are not persisted to our raw bucket by this route. |
| Silver publication | `worker/workflow_worker.py` processes, independently verifies, and publishes tables in cleaned `runs/<run_id>/attempts/<uuid>/`, then records the accepted attempt in `SUCCESS.json`. |
| Cloud chain | `scripts/chain.py`, `worker/chain_worker.py` and `modules/chain/` run silver sources in parallel, then gold, then training. The laptop prepares the requests; it can disconnect after the chain starts. |
| Exercise routing | `worker/exercise_routes.py` is the one table of which gold workflow (`gold` or `exercise_gold`) and trainer (`form_analysis` or `exercise_model`) each exercise uses, and whether the chain can run it. `run_requests`, `chain.py`, `workflow.py` and `exercise_run` read it. To add a trainable exercise, add a line there and to the trainer's own list (`training_worker.EXERCISES` or `exercise_training.EXERCISES`, which run inside the image); `tests/test_exercise_routes.py` fails if they disagree. |
| Gold | `worker/gold_worker.py` stages accepted silver versions and runs `data_pipeline.gold` (sit-to-stand features). Other exercises go through `worker/exercise_gold_worker.py` and `data_pipeline.exercise_gold`. |
| Training | `worker/training_worker.py` invokes `form-analysis-model/form_analysis/training.py` (sit-to-stand) or, through `worker/exercise_training.py`, `form_analysis/exercise_training.py` (shoulder abduction, side leg raise), verifies by retraining from pinned inputs, and gates against a prior accepted model of the same exercise. |
| App promotion | `workflow promote` downloads a registered model to `form-analysis-model/artifacts/<name>/` with pinned checksums and provenance. Deployment of the app remains separate. |

### Shoulder abduction and side leg raise: cloud training

The training workflow trains `shoulder_abduction` and `side_leg_raise` (trainer
`exercise_model`) on an accepted exercise gold run with seeded, exercise-scoped splits
(`exercise_seeded_split_v2`); gold runs from before that split are refused, so build a
fresh one. Training remakes the synthetic faults from the gold run and its pinned silver
runs with the recipe's seed, so they need no upload; verify remakes them and retrains, and
the outputs must match byte for byte. The gate compares the held-out false-alarm and
detection rates with `--baseline-run` (same exercise). Publish the workflow image and apply
dev from `main` (an image published from a branch is replaced by the next apply from `main`),
and commit the pinned digest in `infra/envs/dev/workflow.auto.tfvars`. Check no one is mid-run on
dev; the plan should change only the image digest.

The app currently serves `shoulder-abduction-cloud-v3` (run `train-shoulder-abduction-006` on
`exercise-gold-shoulder-abduction-s3`) and `rehab24-side-leg-abduction-cloud-s2` (run
`train-rehab24-side-leg-raise-s2-001` on `exercise-gold-rehab24-s2`), listed in
`form-analysis-model/exercise_models.json`; each artifact's `cloud-run.json` pins its run. The run IDs
and promoted names in the commands below show the steps; they are not those exact runs.

```powershell
python -m infra.scripts.publish_image --repository 755610386764.dkr.ecr.us-east-2.amazonaws.com/movemint-pipelines
terraform -chdir=infra/envs/dev init "-backend-config=backend.hcl"
terraform -chdir=infra/envs/dev plan -out=dev.tfplan
terraform -chdir=infra/envs/dev apply dev.tfplan
```

```powershell
# Shoulder abduction (UI-PRMD m07): bronze and silver, then a fresh-split gold and training.
# Skip the first two commands if the mobility-20261129-v1 silver run already exists.
python -m infra.scripts.exercise_data --batch mobility-20261129-v1 --exercise shoulder_abduction
python -m infra.scripts.exercise_run --batch mobility-20261129-v1 --exercise shoulder_abduction
python -m infra.scripts.workflow prepare exercise_gold --run-id exercise-gold-shoulder-abduction-s2 `
    --request-file infra/.requests/exercise-gold-shoulder-abduction-s2.json `
    --silver-runs mobility-20261129-v1-shoulder_abduction --fresh-split
python -m infra.scripts.workflow start --request-file infra/.requests/exercise-gold-shoulder-abduction-s2.json --wait
python -m infra.scripts.workflow prepare training --run-id train-shoulder-abduction-001 `
    --request-file infra/.requests/train-shoulder-abduction-001.json `
    --exercise shoulder_abduction --gold-run exercise-gold-shoulder-abduction-s2 --no-baseline
python -m infra.scripts.workflow start --request-file infra/.requests/train-shoulder-abduction-001.json --wait
python -m infra.scripts.workflow promote train-shoulder-abduction-001 --name shoulder-abduction-cloud-v1

# Side leg raise (REHAB24 Ex4): the accepted silver run, a fresh-split gold, then training.
python -m infra.scripts.workflow prepare exercise_gold --run-id exercise-gold-rehab24-s2 `
    --request-file infra/.requests/exercise-gold-rehab24-s2.json `
    --silver-runs rehab24-v1-20261129-r2 --fresh-split
python -m infra.scripts.workflow start --request-file infra/.requests/exercise-gold-rehab24-s2.json --wait
python -m infra.scripts.workflow prepare training --run-id train-side-leg-raise-001 `
    --request-file infra/.requests/train-side-leg-raise-001.json `
    --exercise side_leg_raise --gold-run exercise-gold-rehab24-s2 --no-baseline
python -m infra.scripts.workflow start --request-file infra/.requests/train-side-leg-raise-001.json --wait
python -m infra.scripts.workflow promote train-side-leg-raise-001 --name side-leg-abduction-cloud-v1
```

The same shoulder steps in one command: `exercise_run` makes silver, then gold from it plus any
`--extra-silver-runs` (under the `--gold-run-id` you name), then trains with the default recipe and
waits. It prints whether the gate registered or rejected the model. Reruns reuse accepted runs, and an
accepted gold run is reused only if it was built from the same silver runs. Like `rehab24_run`, it
renews expired AWS credentials while it waits (`scripts/run_monitor.py`). The sit-to-stand `run`
chain refuses exercises that `worker/exercise_routes.py` marks as not chainable: it builds
sit-to-stand gold, and its AWS role can't start exercise gold.

```powershell
python -m infra.scripts.exercise_run --batch mobility-20261129-v1 --exercise shoulder_abduction `
    --extra-silver-runs rehab24-v1-20261129-r2 --gold-run-id exercise-gold-shoulder-abduction-s4 `
    --train train-shoulder-abduction-006 --baseline train-shoulder-abduction-005
python -m infra.scripts.workflow promote train-shoulder-abduction-006 --name shoulder-abduction-cloud-v4
```

The exercise gate scores the baseline model and the candidate on the same reps: the new gold run's
test people, minus anyone in the baseline's training group (`cv_people` in its report), whose reps
the baseline has already seen. The summary's gate names them (`scored_people`). Each report's own test
rates come from its own gold split, so comparing the two reports directly would judge the models on
different people. With `--baseline`, `exercise_run` builds the gold with the baseline's gold run as its
previous run, so the split carries forward and the baseline's training people stay out of the test
set. The gate rejects and says why if no test person is left, or if the baseline was trained on
another gold feature set (`input_version`), since a column can keep its name but change meaning.

The recipe defaults to synthetic weight 0.2, two faults per source rep, from
train_pool and test people (test people's are diagnostics only, never trained on or used in CV); `--seed`,
`--synthetic-weight` and `--no-synthetic` change it. Balance trials are not trained and
must not become supervised examples by assigning cohort labels.

## Attempts and publication

Each execution allows **two full attempts** (the initial attempt plus one retry).
Before every attempt, Step Functions creates a fresh UUID:

```text
cleaned/runs/<run_id>/attempts/<uuid>/
  <dataset>/                 # three canonical Parquet tables (ui_prmd, youtube, kinecal, rehab24, …)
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
The others use `/movemint/<env>/<gold|frontend|training|exercise_gold>-worker` and
`/movemint/<env>/<gold|frontend|training|exercise_gold>`; the chain uses
`/movemint/<env>/chain-worker` and `/movemint/<env>/chain`. Execution payload logging is disabled. Failed,
timed-out, and aborted executions email the environment's `alert_emails`, except exercise gold,
which has no subscribers (`alert_emails = []` in each root's `main.tf`). Inspect task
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
python -m pytest infra/tests data_pipeline/tests -q
terraform -chdir=infra/modules/workflow test
```

## REHAB24: existing S3 videos to silver and exercise gold

The shared silver workflow accepts `rehab24`. Deploy an updated workflow image
and apply the workflow module changes before starting it; the image already
packages the same MediaPipe pose model used by YouTube. The module adds the
`rehab24/` output folder and dataset choice to the existing stage permissions.
Dev and prod allow four hours for silver processing, one hour for verification,
and 8 GiB of memory for silver and exercise gold, sized for the current batch and
configurable per environment. The shared canonical mapper keeps a batch's pose tables
in memory, so larger collections are split into separate source prefixes and runs.

The source batch is
`s3://movemint-dev-raw-8e742d69cf8caccb807928ce66/datasets/REHAB24/v1/`.
Preparation lists that prefix and pins only `Segmentation.csv` and annotated,
non-transposed Ex1/Ex4 30 FPS videos. Other objects are not pinned or downloaded.
All selected objects need S3 versioning; checksums and versions are pinned in the
request before execution. `Segmentation.txt` may be present but is not an input.

```powershell
python -m infra.scripts.workflow prepare rehab24 --run-id rehab24-v1-001 --s3-prefix datasets/REHAB24/v1 --request-file infra/.requests/rehab24-v1-001.json
python -m infra.scripts.workflow start --request-file infra/.requests/rehab24-v1-001.json --wait
python -m infra.scripts.workflow prepare exercise_gold --run-id exercise-gold-rehab24-v1-001 --silver-runs rehab24-v1-001 --fresh-split --request-file infra/.requests/exercise-gold-rehab24-v1-001.json
python -m infra.scripts.workflow start --request-file infra/.requests/exercise-gold-rehab24-v1-001.json --wait
```

Omitting `--s3-prefix` for `prepare rehab24` also selects `datasets/REHAB24/v1`
in the configured environment's raw bucket. To upload a development sample,
provide `--source-dir data/sample-raw-data/REHAB24` instead. Use new run IDs for
new input versions. Run the gold command after silver succeeds.

To run silver and then gold with a resumable local monitor instead:

```powershell
python -m infra.scripts.rehab24_run --run-id rehab24-v1-20261129-r2
```

The monitor saves `infra/.requests/<run-id>-status.json`, refreshes its AWS clients
every four minutes and renews/retries calls that return expired-token errors
(`scripts/run_monitor.py`, shared with `exercise_run`).
It starts gold only after silver publishes an accepted SUCCESS record. Rerunning
the same command attaches to the saved execution or reuses accepted outputs;
use a new run ID after fixing a failed worker. Both processing stages execute on
AWS, while this local monitor must stay running to launch gold. Source annotations
use one-based inclusive endpoints, converted to `[first_frame - 1, last_frame)`.
Every selected video is decoded before inference so out-of-range annotations fail early.

Silver attempts contain `rehab24/{recordings,pose_frames,rep_annotations}.parquet`.
Verification checks canonical schemas, the decoded source timeline and recording
bounds, source identity, model/annotation hashes and every repetition label and
boundary. It decodes videos without rerunning MediaPipe. Gold pins the accepted
silver SUCCESS record and independently recomputes its measurement tables during
verification. Accepted gold attempts contain
`exercise_gold/{movement_features,balance_trials,participant_splits,feature_dictionary}.parquet`.
Each stage publishes through the existing conditional SUCCESS record protocol.

Use `exercise_gold` for Ex1/Ex4. The `gold` workflow and the automatic chain remain
specific to sit-to-stand. Exercise gold (`exercise_v5`) combines shoulder, moving-arm and
moving-leg measurements, preserves dataset correctness labels and keeps both camera views of a
participant in one split. Exercise gold itself trains nothing; the training workflow does
([above](#shoulder-abduction-and-side-leg-raise-cloud-training)).
