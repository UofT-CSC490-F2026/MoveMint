# Rep-level heuristic feedback

Set these in **`form-analysis-model/.env`** (the file must be named `.env`; `.env.example` is the template), then restart the backend. Exported process environment variables override the file, so `backend/.env` values only apply if you export them, and the API Docker images set `FORM_FEEDBACK_MODE=heuristic` and `FORM_FAST_LIVE_ENABLED=true` directly:

```dotenv
FORM_FEEDBACK_MODE=heuristic
FORM_FAST_LIVE_ENABLED=true
FORM_HEURISTIC_THRESHOLD=0.35
FORM_HEURISTIC_ACCOMMODATION_REPS=5
```

Use `FORM_FEEDBACK_MODE=llm` to restore the old LLM path. **`llm` is also the code default when nothing is set**, with fast live inference off, so a local backend without `form-analysis-model/.env` silently runs the old path. No frontend flag or OpenAI key is needed for heuristic mode. Use `VITE_USE_MOCKS=false` to connect the frontend to the backend. The existing completed-attempt → `/api/coaching` → NDJSON → spoken cue flow carries heuristic feedback, including its source and selected issue. Saved complete sets also contain `assessment.heuristic_feedback`.

Set `FORM_HEURISTIC_ONLY=true` in `form-analysis-model/.env` alongside `FORM_FEEDBACK_MODE=heuristic` to assess every exercise with geometric checks alone, even when references exist. This skips model loading and classification. Responses report `heuristic_only=true`, `classifier_enabled=false`, and `assessment_basis=heuristic_only`. No classifier probability is reported. Restart the backend after changing settings. The switch defaults to false and applies to every exercise registered in the engine (sit-to-stand, side leg raise and shoulder abduction).

When three usable selected baseline reps are available, each heuristic is personalized immediately. Measure the nonnegative deviation for each baseline rep using its recording's standing calibration, then take the arithmetic mean per check. The current rep's adjusted score is `clip(current deviation - mean baseline deviation, 0, 1)`; the existing global/per-check threshold applies afterward. For example, a baseline deviation of 0.6 and current deviation of 0.7 produce a score of 0.1, accepted with the default 0.35 tolerance. A current deviation of 1.1 produces 0.5 and triggers feedback. Subtraction happens before clipping so large baseline deviations do not conceal further worsening. Checks missing from any of the three references retain their default tolerance. Fewer than three measurable references use the original checks. Baseline measurement never increments failure counts.

The profile is cached per participant, exercise, camera view, and server-selected reference IDs, warmed by `/api/coaching/prepare`, and shared by live and saved-session assessments. Metadata includes `form_analysis.heuristic_baseline` (rep count and means), `heuristic_baseline_reps`, and feedback `raw_scores`, `baseline_scores`, and adjusted `scores`. Existing three-failure temporary accommodations still apply to deviations beyond the personalized tolerance. Baselines describe the person's usual movement; these prototype checks do not establish its clinical safety.

With `FORM_HEURISTIC_ONLY=false` and three usable approved references, the classification model and its required feature preprocessing remain: geometric feedback runs for incorrect completed reps. Heuristic mode skips model attribution and all LLM generation. Without three usable references, every supported exercise uses geometric checks directly for feedback and rep acceptance. The baseline-relative classifier is skipped, no probability is reported, and `assessment_basis=heuristic_without_baseline` identifies the fallback. Reps pass when every check is within tolerance, or can count through the existing temporary accommodation. Poor pose tracking or failed standing calibration still prevents assessment. A classifier error without a supported heuristic finding receives no invented correction when the classifier is used.

For clinic patients, every exercise, sit-to-stand included, is locked until the clinician approves a baseline, in either feedback mode. Free accounts without a care team instead get a `self_guided` baseline at sign-up (`backend/app/self_guided.py`): it unlocks their starter plan but has no reference reps, so their reps take the `heuristic_without_baseline` path above. The short standing camera calibration is always required; it is separate from the movement baseline.

`FORM_BASELINE_GATE_ENABLED` (default `true`) controls the personal range-and-distance gate that runs alongside the classifier when an approved baseline exists; see the [model README](../form-analysis-model/README.md#range-and-distance-acceptance-gate).

## Fast live inference

`FORM_FAST_LIVE_ENABLED=true` requires heuristic mode and replaces the live recording pipeline with in-memory processing. It skips live JSON/Parquet writes, repeat processing of previous reps, and repeat calibration/reference loading. Calibration and approved reference measurements are cached per recording/reference scope. On the first request the frontend sends calibration and the recording so far; subsequent requests send frames from the last completed rep's arrival plateau onward. That short standing hold supplies the next rep's starting posture. Incoming windows are validated once at the API boundary; pose quality and feature checks remain enabled. Only new completed reps are classified. The existing classifier still performs its small, three-reference normalization arithmetic.

The server communicates its enabled mode and window cursor through `coaching_transport`; no frontend environment switch is needed. Expired context, backend restarts, or changed approved references cause HTTP 409 and one automatic retry with the complete local snapshot. Caches are bounded to 128 contexts and expire after 30 minutes idle. Cold requests measure approved references once in memory, so first-request latency can be higher. Cache state is process-local; multiple workers can require additional bootstrap retries. Full session uploads retain the durable pipeline and the complete recording.

Opening the sit-to-stand safety check calls authenticated `/api/coaching/prepare` in the background to warm the model and approved reference cache before the first rep. Live requests show a checking status immediately. If segmentation has not found a new completed rep, the frontend captures fresh frames and retries at most twice, then explains that it could not identify a completed movement. Unassessable reps show the backend's reason. Backend `Fast coaching` logs include received frame count, assessment statuses, and server processing time.

Set `FORM_FAST_LIVE_ENABLED=false` to restore the original live preprocessing pipeline while keeping heuristic feedback. For the original LLM system, also set `FORM_FEEDBACK_MODE=llm`. Backend startup logs report both effective settings, and each coaching snapshot includes them in `form_analysis`.

## Sit-to-stand scores

All checks use the entire rep's MediaPipe **world** positions. Coordinates are never treated as image pixels. Each joint angle divides by its own limb lengths, making it invariant to height, translation, and limb proportions. Standing calibration supplies the upright torso direction, removing camera pitch/roll and accommodating habitual standing posture. This does not measure chair contact or infer pain, load, or clinical safety.

| Issue | Score before clipping to [0,1] |
| --- | --- |
| extension | Largest knee/hip shortfall at the **completed standing phase**: `(calibrated target - 5° - standing angle) / 20°`; each target is capped at 175° |
| depth | `(10th-percentile knee angle - 110) / 35` |
| excessive_depth | `(90 - 10th-percentile knee angle) / 20` |
| trunk_lean | `(25th-percentile standing-phase lean from calibrated upright - 15) / 25` |
| asymmetry | `(90th-percentile absolute left/right knee difference - 10) / 25` |
| feet_too_narrow | `(.9 - median lateral ankle spacing / calibrated shoulder width) / .3` |
| feet_too_wide | `(median lateral ankle spacing / calibrated shoulder width - 1.1) / .3` |
| knee_valgus | `(90th-percentile inward knee drift beyond calibrated alignment / shoulder width - .10) / .35` |
| lateral_lean | `(90th-percentile sideways torso lean - 5°) / 15°` |
| heel_lift | `(90th-percentile heel-over-toe height / foot length - calibrated ratio - .15) / .3` |
| fast_descent | `(.45 - seconds through the middle 60% of downward knee motion) / .35` |

Negative scores become zero. Percentiles reduce single-frame noise. Both knees contribute to the mean depth angle, while extension checks each knee and hip individually. In standing-start cycles, extension uses the final 200 ms, so a straight initial posture cannot hide a bent finish. Seated-start cycles use the middle standing phase. Healthy forward lean during the transition does not trigger the standing-posture cue.

Stance width, inward knee drift, and lateral lean require a frontal view with shoulders still oriented close to calibration. Heel lift requires side-view heel/toe landmarks with sufficient confidence and nonzero foot length; missing geometry omits this score. Descent timing requires finite timestamps and at least 30° knee excursion. These checks measure geometry and timing, not foot pressure, balance, seat contact, or a clinical diagnosis.

Frames need exactly one pose, finite coordinates, and visibility/presence at least 0.5 when supplied. At least eight frames and 80% of the rep must be usable; standing calibration needs five frames. `Tolerances` exposes geometric deadbands/scales through the optional `tolerances=` argument. Engine score thresholds still apply afterward: at the default .35 threshold, stance cues begin outside approximately .795–1.205 shoulder widths, and the excessive-depth cue begins below 83°. The numerical defaults are prototype tuning parameters and need evaluation on representative recordings before deployment.

The cues follow [NARI's sit-to-stand guidance](https://www.nari.net.au/FAQs/qr-sit-to-stand) on shoulder-width stance, aligned knees, upright posture, and controlled movement; [NHS guidance](https://www.nhs.uk/live-well/exercise/strength-exercises/) on right-angle sitting, slight forward lean, and slow lowering; and [CDC chair-stand instructions](https://www.cdc.gov/steadi/media/pdfs/STEADI-Assessment-30Sec-508.pdf) on flat feet and full standing. NHS specifies hip width, while NARI specifies shoulder width; the application uses the requested shoulder-width target with tolerance. Neither source establishes these numerical detector cutoffs. Knee bend below 90° is only a depth proxy and cannot establish that a person went below the chair.

Scores strictly above the configurable threshold are eligible. Only the largest eligible score gets a randomly selected short, polite response. `Config(thresholds={"depth": .5})` overrides a specific issue's tolerance. `scores`, `selected`, `reason`, and `accommodated` remain available for inspection.

After three **coaching selections** for an issue, the following five completed rep indices suppress that issue; other issues remain eligible. The third cue is still given. If all above-threshold issues are suppressed, `accepted_with_accommodation=true` allows the frontend to count the rep. Below-threshold scores alone never override an incorrect classifier result. Suppression expires automatically and never changes the classifier result. Counts are cumulative within the recording, not necessarily consecutive. Retries reuse results and do not advance counts. State is isolated by authenticated participant, recording session, and exercise, expires after 30 minutes idle, and is bounded to 128 sessions with 256 cached results each. State is process-local; restarting or routing to another worker resets accommodation. Use sticky routing or shared storage if continuity across workers is required.

## Extend

### Side-leg abduction

`form_heuristics/side_leg_raise.py` is registered as `side_leg_raise`, the same
exercise ID used by the leg-abduction model and REHAB24 pipeline. It follows the
existing `measure(rep_frames, calibration_frames, camera_view)` and `RESPONSES`
interface. It uses ranking, three-reference personalization and retry caching.
Height is also reviewed when the classifier accepts a side-leg rep, so a model
pass cannot skip the `too_low` requirement. This extra review checks height alone;
the other model verdicts keep their existing behavior. Repeated `too_low` failures
do not receive an automatic temporary accommodation. Other checks retain their
existing accommodations. No model, NumPy or network import is required by the heuristic.

The payload uses the existing 33-point `world` arrays, `n_poses=1`, `t_ms` timestamps
and standing calibration window. Calibration needs five usable frames. A rep needs
eight usable frames and 80% coverage, with finite required joints and supplied
visibility/presence at least 0.5. Angles are invariant to body scale; the calibrated
upright and hip line account for camera rotation and neutral standing posture.
Missing or degenerate geometry returns `None`, without a corrective cue.

The moving leg is selected using its smoothed three-dimensional thigh excursion
from the calibrated rest pose. Similar movement on both legs is treated as
ambiguous. Three-frame medians and percentiles reduce tracking spikes. Checks at
the top use frames within 10 degrees of the 90th-percentile thigh excursion.

| Issue | Nonnegative deviation before clipping | Supported views |
|---|---|---|
| `too_low` | `(30° - frontal-plane lift beyond calibrated rest) / 10°` | front, oblique |
| `knee_bent` | `(calibrated knee target - 5° - top-phase knee angle) / 20°`; target capped at 175° | any supplied view with usable joints |
| `leg_forward` | `(75th-percentile horizontal thigh deviation from the outside direction - 15°) / 30°` | side, oblique |
| `hip_hike` | `(90th-percentile rise of moving hip relative to other hip and calibration, in torso lengths - .03) / .10` | front, oblique |
| `knee_back` | `(-25th-percentile signed horizontal thigh angle - 15 degrees) / 30 degrees`; positive angle is forward | side, oblique |
| `trunk_lean` | `(90th-percentile sideways torso tilt from calibrated upright - 5°) / 15°` | front, oblique |

View-sensitive scores require the current hip axis to remain aligned with
calibration (dot product at least .85), including at least 80% of the top phase.
Unsupported checks are omitted rather than given a passing score. Forward-plane
checks are also omitted for a nearly vertical thigh. With no identifiable leg
movement, a reliable frontal view can report only `too_low`; other views return
insufficient data. Equal saturated scores prioritize direction/alignment before
asking for a larger lift. The engine still selects at most one cue.

With the default score threshold of 0.35 and no personal range offset, the
30-degree height target rejects measured lifts below about 26.5 degrees; the old
20-degree target and 20-degree scale allowed lifts as low as about 13 degrees.
Approved baseline references continue to personalize the range requirement.

`Tolerances` exposes the numeric defaults as keyword overrides. These are prototype
tuning settings, not prescribed ranges of motion. The movement cues are consistent
with [NHS sideways-leg-lift guidance](https://www.nhs.uk/live-well/exercise/strength-exercises/)
on a comfortable sideways lift and avoiding body tilt; that guidance does not
validate these numerical detector cutoffs. Knee geometry does not measure pain,
balance, foot pressure, assistance from a chair or clinical safety.

The engine's leg wrapper requests **unclipped** deviations, so personal reference
scores are subtracted before clipping just as for sit-to-stand. For example:

```python
from form_heuristics import FeedbackEngine

engine = FeedbackEngine()
# payload["exercise_id"] == "side_leg_raise"; rep has completed assessed boundaries.
profile = engine.baseline_profile(reference_recordings)  # three separate (payload, rep) pairs
feedback = engine.evaluate(payload, rep, baseline=profile)
```

`leg_forward` measures forward drift only; `knee_back` separately measures the
raised knee drifting behind the hip. It does not estimate knee hyperextension.
Both use the calibrated anatomical forward axis.

Tests cover both legs, six deviations, camera
rotation/scale/translation, visibility failures, ambiguous motion, view exclusions,
baseline subtraction, classifier gating, retries and accommodations.

Side-leg capture, rep segmentation and model routing now use the shared coaching
API and frontend counter registry. Approved references personalize the heuristic
and classifier through the same live and saved-session paths as sit-to-stand.

**Attempt detection** uses median standing calibration and causal three-frame
median smoothing in both the browser and backend. Side-leg lifts start with a
6-degree excursion and 4-degree rest band; arms use 12 and 8 degrees. The return
band adapts to a quarter of the lift's excursion (capped at 12 degrees for legs,
25 for arms), with its rest band as the minimum and half the lift as the maximum.
This allows consecutive raises and modest standing offsets without requiring an
exact match to the initial pose. After a counted return, both detectors clear
the old peak and require a fresh lift from the returned excursion (or a lower
rest observed afterward). Holding still cannot repeatedly re-arm the counter.
The raised phase and return each require 200 ms.

Detection uses the torso and proximal limb joints; a briefly hidden wrist or
ankle cannot erase a visible upper-arm/thigh lift. Full form measurements still
require all assessment joints and 80% coverage, so detecting an attempt does not
automatically accept it. Missing detection joints interrupt holds; more than
500 ms without usable tracking discards the attempt. These thresholds allow
shallow attempts to reach coaching; they do not set the acceptable exercise
range. A sustained opposite-side lift receives a local reminder of the prescribed
side instead of leaving the user without an explanation.

Fast live contexts retain compact timestamped angles between requests. Only new
frames are converted to angles; segmentation reuses the complete signal, so an
incremental upload cannot reset the rest offset, smoothing or return phase and
create different reps from a saved recording. Old poses are not retained for this
history, and previously assessed reps are not classified again.

### Arm abduction

`form_heuristics/shoulder_abduction.py` is registered as `shoulder_abduction`,
matching the arm model and data schema. It uses the same completed-rep interface,
incorrect-classifier gate, three-reference baseline subtraction, cue ranking,
retry cache and temporary accommodations as the other modules. One exception to the
gate: the shoulder model's recipe sets `heuristic_overrides: {"elbow_bent": 0.5}`
(`form-analysis-model/form_analysis/exercise_model.py`), so on a rep the classifier
passed the engine still checks `elbow_bent` at a stricter 0.5 threshold, and a clear
elbow bend fails the rep and gets the elbow cue. Its runtime uses
only the Python standard library.

Required joints are shoulders (11, 12), elbows (13, 14), wrists (15, 16), and
hips (23, 24); leg tracking is not required. Calibration needs five usable frames,
and the rep needs eight usable frames and 80% coverage. Confidence and finite-value
checks match the existing modules. The moving arm is identified from smoothed
three-dimensional excursion relative to standing calibration. Similar motion in
both arms is ambiguous and returns insufficient data. Top-phase frames lie within
20 degrees of the 90th-percentile excursion.

| Issue | Nonnegative deviation before clipping | Supported views |
|---|---|---|
| `too_low` | `(80 degrees - frontal lift beyond calibrated rest) / 30 degrees` | front, oblique |
| `elbow_bent` | `(calibrated elbow target - 5 degrees - 25th-percentile top-phase elbow angle) / 20 degrees`; target capped at 175 degrees | any view with usable joints |
| `arm_plane` | `(75th-percentile horizontal upper-arm deviation from the outside direction - 15 degrees) / 30 degrees` | side, oblique |
| `shoulder_hike` | `(90th-percentile shoulder rise relative to the other shoulder and calibration, in torso lengths - .03) / .25` | front, oblique |
| `trunk_lean` | `(90th-percentile sideways torso tilt from calibrated upright - 5 degrees) / 15 degrees` | front, oblique |

In the app the engine measures with `signed=True`: values below zero are kept, and the mean of the
three reference reps is subtracted before clipping, so every check compares a rep with that
person's own raise. For example, references reaching 150 degrees and a rep reaching 120 degrees
give `too_low` about 1.0, although both clear the 80-degree floor. In a one-off replay on 170
UI-PRMD m07 reps (not saved in the repository), this cued 91 of 100 incorrect reps (63 of 69
low raises as `too_low`; 2 before) against 40 before. `measure()` called directly still returns
nonnegative scores.

The arm-plane check covers both forward and backward drift. View-sensitive checks
require hip-axis alignment with calibration (dot product at least .85) for 80% of
the rep and top phase. Nearly vertical upper arms omit the plane check. A still
frontal recording can report only low range; other views return insufficient data.
Alignment issues take precedence over low range when scores tie. Three-frame
medians and percentiles reduce tracking spikes. Geometry is invariant to scale,
translation and joint camera/calibration rotation.

`Tolerances` exposes all numeric defaults. These are prototype tuning settings,
not prescribed ranges of motion or validated clinical thresholds. Personalized
baseline scores are subtracted before clipping. This module provides registry
support for completed single-arm repetitions. The app's `arm_abduction` ID now
resolves to this canonical analysis ID and uses the shared live API, capture and
classifier routing. Standing calibration is required; seated prescriptions remain
manual. Tests cover both arms, all five deviations,
view exclusions, tracking failures, invariance, baselines, retries and accommodation.

### Adding further exercises

Add an exercise module with `measure(rep_frames, calibration_frames, camera_view)` returning `{issue_id: score}` or `None` for insufficient data, plus a response tuple for each issue. Register it through `FeedbackEngine.register(exercise_id, measure, responses)`. The classifier, segmentation, and frontend must also support the new exercise. No changes to ranking or accommodation are needed.

Run tests from the repository root:

```powershell
form-analysis-model/.venv/Scripts/python.exe -m pytest form-analysis-heuristic/tests -q
```
