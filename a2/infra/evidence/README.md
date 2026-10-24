# Deployment and verification evidence

Dated records of what was deployed and verified. The other documents describe
how the platform works now; this folder records what was true at a point in time.
Machine-readable details (task ARNs, image digests, S3 locations, hashes) are in
[step1-2.json](step1-2.json) and [step3.json](step3.json).

Account region for all records: `us-east-2`.

## Changes since the last recorded deployment

These were made in code after the October 23, 2026 deployment. Whether each has
been applied is not recorded yet; add a dated entry below when it is.

- Invalid input fails immediately as `InvalidRunInput` instead of retrying (worker exit code 2).
- Each workflow stage's role writes only its own objects; multipart permissions are process-only.
- S3 lifecycle rules: abort incomplete uploads after 7 days; expire old cleaned versions after 90 days.
- Provider `default_tags` replace per-resource tags (tag-only updates expected in the plan).
- Workflow failure alerts (SNS email), account budget (foundation), and task sizing variables.
- Environment roots split into standard files; image repository passed in from each root.

Applying these needs a new workflow image (for the worker change), a dev plan
and apply, and a foundation apply by the holder of its state (for the budget).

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
