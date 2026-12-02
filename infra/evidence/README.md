# Deployment and verification evidence

Dated records of what was deployed and verified. The other documents describe
how the platform works now; this folder records what was true at a point in time.
Machine-readable details (task ARNs, image digests, S3 locations, hashes) are in
[step1-2.json](step1-2.json) and [step3.json](step3.json).

Account region for all records: `us-east-2`. Web app releases are also recorded in git:
`infra/envs/prod/api.auto.tfvars` names the live API image digest and its release note.

## December 1, 2026: current prod API release (pointer, no separate record)

`infra/envs/prod/api.auto.tfvars` pins release `api-20261201T232049Z-c9abec6f`
(`sha256:b19291ca…bab8a4`), serving `kinecal-v4` (sit-to-stand), `shoulder-abduction-cloud-v3` and
`rehab24-side-leg-abduction-cloud-s2`. No evidence file was written for this release. Where each model
came from:

- `shoulder-abduction-cloud-v3`: dev run `train-shoulder-abduction-006` on
  `exercise-gold-shoulder-abduction-s3`, pinned in the artifact's `cloud-run.json`.
- `rehab24-side-leg-abduction-cloud-s2`: dev run `train-rehab24-side-leg-raise-s2-001` on
  `exercise-gold-rehab24-s2`, pinned the same way.
- `kinecal-v4`: trained with `form-analysis-model/train.py` outside the cloud workflow (its
  `report.json` names a local gold folder); the cloud sit-to-stand chains that reproduced the earlier
  recipe are in [docs/cloud-training-results.md](../../docs/cloud-training-results.md).

## November 30, 2026: three-exercise inference release on the prod API

[inference-release-00bf1d4.json](inference-release-00bf1d4.json) records the prod API release (source
commit `00bf1d4`) that added live assessment for shoulder abduction and side leg raise next to
sit-to-stand: the image digest and its base, each model's path and SHA-256, the source files' hashes,
and the checks. 148 local model and heuristic tests passed; on the native arm64 image, three completed
repetitions per exercise went through reference selection, classifier assessment, heuristic feedback and
NDJSON events, without writing application records. Public health passed and unauthenticated coaching
returned 401. The frontend and database were unchanged. The record includes the rollback container and
image.

## November 28, 2026: additional exercises through bronze, silver and gold on dev

Batch `mobility-20261128-v1` persists actual selected raw skeleton bytes in the
dev raw bucket under `datasets/<exercise>/mobility-20261128-v1/`. KINECAL's
123,019 source frames were downloaded and checked against the provider's size/MD5
inventory; the repository's existing UI-PRMD segmented m06 copy contributed
200 repetitions (400 paired files). Its measured source scale is centimetres.

All four Fargate silver executions and `exercise-gold-mobility-20261128-v1`
finished successfully. Independent verification covered every input window and
compared persisted tables to recomputation from pinned source versions.

| Exercise | Accepted silver recordings | Pose frames | Gold rows |
|---|---:|---:|---:|
| Single-leg balance, eyes open | 48 | 27,881 | 48 trials |
| Tandem stance | 77 | 45,360 | 77 trials |
| Semi-tandem stance | 83 | 49,778 | 83 trials |
| Standing straight-leg raise | 200 | 12,609 | 200 labelled reps |

Gold has 408 usable measurement rows, 96 participant split rows and a 20-feature
dictionary. Balance labels and rep indices stay null; recording duration is not
an inferred successful hold. These measurement tables are separate from the
sit-to-stand trainer's gold schema. No model training was started.

[Machine-readable evidence](extra-exercises-20261128.json) records the actual
execution ARNs/statuses, bronze source versions/checksums, accepted `SUCCESS.json`
versions, image digest, output versions/checksums and row-quality audit.
The dev release passed native MediaPipe CPU smoke checks, 78 targeted Python
checks and 12 mocked Terraform checks. Deployment replaced 13 task revisions and
added the measurement gold workflow; no bucket or existing subscription changed.
The new gold topic has no email subscribers. Prod was not deployed.

## Next records

The code changes made after the October 23 deployment (`InvalidRunInput` exit code 2,
per-stage write paths, S3 lifecycle rules, `default_tags`, failure alerts, task sizing
variables, the backup vault and plan, and the gold, frontend and training workflows)
were applied to the foundation, dev and prod on October 24 (below), together with the
merged pinned bucket names. Planned next record:

- **Restore drill:** a recorded run of the data-bucket restore (`scripts/restore.py`, covered by
  unit tests) and the web app's teardown → restore → relink, on the on-demand dev app
  ([infra/README.md](../README.md#environments)).

## October 24, 2026: prod promoted and all five workflows on prod

Prod was promoted with the release tested on dev (`workflow-20261024T065413Z-e6662a44`,
`sha256:543c1493…7678b`), copied from dev's `workflow.auto.tfvars` rather than rebuilt.
Prod's existing state matched the code's resource addresses, and its pinned bucket names
(`recovery.auto.tfvars.json`) matched the live buckets.

- **Apply:** 90 added, 26 changed, 3 destroyed. The destroys were the silver workflow's
  three task definitions, replaced by new revisions; no execution was running. No bucket
  was replaced. Added the gold, frontend and training state machines, the
  `movemint-prod-data` backup plan (35-day retention), and failure-alert topics with the
  same four subscriptions as dev (pending confirmation). The silver workflow has the
  60-minute process stage and 3-hour execution limit, confirmed on the live state machine.
  A replan afterwards showed no changes.
- **Test runs**, all `SUCCEEDED` with `SUCCESS.json` naming the release digest:

| Workflow | Run ID | Accepted output |
|---|---|---|
| Clinical silver | `clinical-20261024-prod` | 200 recordings, 18,808 pose frames, 200 annotations, 10 participants; 400 sources SHA-256 checked |
| YouTube silver | `youtube-20261024-prod` | Full curated manifest: 5 videos (583,797,077 bytes verified), 18 recordings, 6,952 pose frames (6,924 detected), 25 annotations; 30 minutes |
| Gold | `gold-20261024-prod` (`gold-20261024T105744Z-565424bb`) | 225 rep features, 15 baselines, 15 splits. ui_prmd: 200 reps (100 correct, all usable), 2 test + 8 train_pool. youtube: 25 reps (17 correct, 20 usable), 2 test + 3 train_pool; fresh split |
| Frontend | `frontend-20261024-prod` | 4 sessions from 1 participant: 1,580 pose frames, 7 reps, 4 calibrations, 1 baseline |
| Training | `train-20261024-prod` | `senior_pooled_v1`: selected rules_v1 / `relative_only`; gate passed; status `registered` (model `20261024T110139Z-rules_v1-relative_only`); 2,200 prediction rows |

Prod's gold differs from dev's because prod's gold used the full YouTube manifest, which
includes incorrect reps, so YouTube participants now also enter train_pool. Dev's gold
used the October 23 four-clip YouTube run (11 correct reps, all test).

## October 24, 2026: foundation, dev release and all five workflows on dev

Release `workflow-20261024T065413Z-e6662a44`
(`movemint-pipelines@sha256:543c14936ad36e56ca2409245a709462bbc0f8b59d8c6fcf2feb4fd17497678b`),
built and pushed with `scripts/publish_image.py` on Docker 29.9.2. The image's smoke
test passed native CPU inference and non-root scratch checks and imported the gold,
frontend and training workers. The previous image predated those workers.

- **Foundation:** restored from `bootstrap/foundation.tfstate`, applied (2 added,
  3 tag-only changes, 0 destroyed), and the updated state copied back to the state
  bucket (SHA-256 checked). Added the `movemint-backups` vault and the S3 opt-in for
  AWS Backup in `us-east-2`.
- **Dev:** applied 90 added, 26 changed, 3 destroyed. The three destroys were the
  silver workflow's task definitions, replaced by new revisions for the new image;
  no execution was running. No bucket was replaced. Added the gold, frontend and
  training state machines, the `movemint-dev-data` backup plan, and failure-alert
  topics. A replan afterwards showed no changes.
- **Alerts:** four team addresses subscribed to each of the four topics (16
  subscriptions), passed through the git-ignored `envs/dev/alerts.secret.tfvars` (now `alerts.local.auto.tfvars`).
  All were pending confirmation at the time of this record.
- **Test runs**, all `SUCCEEDED` with `SUCCESS.json` naming the release digest above:

| Workflow | Run ID | Accepted output |
|---|---|---|
| Clinical silver | `clinical-20261024-infra` | 200 recordings, 18,808 pose frames, 200 annotations, 10 participants; 400 sources SHA-256 checked; exact equality with the local mapping |
| Gold | `gold-20261024-infra` (`gold-20261024T070917Z-b5f05dac`) | 211 rep features, 13 baselines, 13 splits. ui_prmd: 200 reps (100 correct, all usable), 2 test + 8 train_pool. youtube: 11 reps (all correct and usable), 3 test. Inputs: `clinical-20261024-infra` and the Oct 23 `workflow-youtube-20261023`; fresh split |
| Frontend | `frontend-20261024-infra` | 4 sessions from 1 participant: 1,580 pose frames, 7 reps, 4 calibrations, 1 baseline; fresh baselines |
| Training | `train-20261024-infra` | `senior_pooled_v1`: selected logreg / `relative_only`; gate passed; status `registered` (model `20261024T071643Z-logreg-relative_only`); 2,110 prediction rows. The git registry was not changed |
| YouTube silver | `youtube-20261024-infra` | Full curated manifest: 5 videos (583,797,077 bytes verified), 18 recordings, 6,952 pose frames (6,924 with a detected pose), 25 annotations. Exercised the per-stage YouTube write paths |

- **YouTube timeout:** the first YouTube execution (`…-3e32c9bf`) failed as
  `PipelineAttemptsExhausted`. Both attempts hit the 20-minute process limit, the
  first after 14 of 18 clips, before writing any output. Dev's silver workflow was
  then given a 60-minute process stage and a 3-hour execution limit (1 changed,
  mirrored in prod's code but not applied there). The rerun (`…-0cf28a26`) took
  29 minutes and succeeded on its first attempt.

- **Prod correction:** the October 23 entries say prod was not applied. Prod's state
  file was written on October 24 at 00:56 EDT, and `movemint-prod-pipeline` exists,
  so prod was applied after those entries. Its contents were not inspected for this record.

## October 23, 2026: manual workflow on dev (step 3)

- Clinical and YouTube executions both completed processing, verification, and
  publication; all six tasks exited with code 0. The accepted tables and reports
  were read back independently and SHA-256 checked. No tasks remained running.
- Clinical: 200 recordings, 18,808 pose frames, 200 annotations.
- YouTube: a separate smoke manifest of the three cached videos (four clips)
  produced 4 recordings, 3,472 pose frames, and 11 annotations. The full curated
  manifest's other two videos must be cached before a complete run.
- An invalid manifest failed after two distinct attempts and produced no success
  record, before the valid rerun. (This retry behaviour has since been changed; see above.)
- 84 regression tests passed; native CPU inference and non-root scratch checks
  passed in the published container.
- Dev re-planned with no changes; all three roots validated. Prod pinned the same
  image, and its plan would add 46 resources. Prod was not applied.

## October 23, 2026: foundation and clinical Fargate task (steps 1–2)

- Foundation and clinical compute deployed to dev; the original raw and cleaned
  buckets were preserved. Prod's backend was configured and its plan would add
  30 resources. Prod was not applied.
- Fargate run `clinical-20261023T232155Z-2496c53a` exited with code 0 and passed
  source SHA-256 checks, schema/metadata validation, and exact equality with an
  independent local mapping: 400 source files (24,174,166 bytes), 200 recordings,
  18,808 pose frames, 200 annotations, 10 participants.
- A recovery snapshot of the pre-run dev data verified 413 objects
  (100,034,289 bytes). This verified the copy; a restore was not tested.
- 71 non-gold pipeline and infrastructure tests passed.

## October 23, 2026: local pipeline runs against dev S3

Buckets: raw `movemint-dev-raw-8e742d69cf8caccb807928ce66`, cleaned
`movemint-dev-cleaned-09e1d2919f67d893f0c0b68367`.

- **Clinical** `clinical-20261023T214215Z-391a57bc`: all 400 uploaded files
  (24,174,166 bytes) passed SHA-256 checks. Outputs: 200 recordings, 18,808 pose
  frames, 200 annotations for 10 participants, matching an independent local mapping.
- **YouTube** `youtube-20261023T215533Z-177e062f`: three videos plus sidecars
  (66,119,646 bytes) passed SHA-256 checks, and the manifest matched byte for byte.
  Outputs: 4 recordings, 3,472 pose frames, 11 annotations. A pose was detected in
  all 3,472 frames: 630 in `-w4DXEG-E7M_01`, 2,056 in `6ZewaAumizY_01`, and 393 each
  in `ITv-_BkcrD0_front` and `ITv-_BkcrD0_side`. Stored poses matched the inference
  results, and 22 YouTube unit tests passed.
- The front and side clips of `ITv-_BkcrD0` show the same physical repetitions, so
  annotation counts are not counts of unique movements.

These record completed runs; they do not guarantee the objects are still retained.
