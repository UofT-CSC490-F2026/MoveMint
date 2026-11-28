# Rep-level heuristic feedback

Set these in the **backend process environment** (or copy/export `backend/.env.example`), then restart it:

```dotenv
FORM_FEEDBACK_MODE=heuristic
FORM_HEURISTIC_THRESHOLD=0.35
FORM_HEURISTIC_ACCOMMODATION_REPS=5
```

Use `FORM_FEEDBACK_MODE=llm` to restore the old path (also the compatibility default when unset). No frontend flag or OpenAI key is needed for heuristic mode. Use `VITE_USE_MOCKS=false` to connect the frontend to the backend. The existing completed-attempt → `/api/coaching` → NDJSON → spoken cue flow carries heuristic feedback, including its source and selected issue. Saved complete sets also contain `assessment.heuristic_feedback`.

The classification model and its required feature preprocessing remain. Heuristic mode skips model attribution, legacy feedback checks, and all LLM generation. Only segmented completed reps classified `assessed` and `predicted_correct=false` receive geometric analysis. References, correct reps, unreliable tracking, and unsupported exercises receive no corrective cue. A classifier error without a supported heuristic finding also receives no invented correction.

## Sit-to-stand scores

All checks use the entire rep's MediaPipe **world** positions. Coordinates are never treated as image pixels. Each joint angle divides by its own limb lengths, making it invariant to height, translation, and limb proportions. Standing calibration supplies the upright torso direction, removing camera pitch/roll and accommodating habitual standing posture. This does not measure chair contact or infer pain, load, or clinical safety.

| Issue | Score before clipping to [0,1] |
| --- | --- |
| extension | `(170 - 90th-percentile knee angle) / 25` |
| depth | `(10th-percentile knee angle - 110) / 35` |
| trunk_lean | `(90th-percentile angle from calibrated upright - 45) / 30` |
| asymmetry | `(90th-percentile absolute left/right knee difference - 10) / 25` |

Negative scores become zero. Percentiles reduce single-frame noise. Both knees contribute to the mean knee angle. Symmetry is evaluated only in front view. Frames need exactly one pose, finite coordinates, and visibility/presence at least 0.5 when supplied. At least eight frames and 80% of the rep must be usable; standing calibration needs five frames. The numerical defaults are prototype tuning parameters and need evaluation on representative recordings before deployment.

Scores strictly above the configurable threshold are eligible. Only the largest eligible score gets a randomly selected short, polite response. `Config(thresholds={"depth": .5})` overrides a specific issue's tolerance. `scores`, `selected`, `reason`, and `accommodated` remain available for inspection.

After three **coaching selections** for an issue, the following five completed rep indices suppress that issue; other issues remain eligible. The third cue is still given. If all above-threshold issues are suppressed, `accepted_with_accommodation=true` allows the frontend to count the rep. Below-threshold scores alone never override an incorrect classifier result. Suppression expires automatically and never changes the classifier result. Counts are cumulative within the recording, not necessarily consecutive. Retries reuse results and do not advance counts. State is isolated by authenticated participant, recording session, and exercise, expires after 30 minutes idle, and is bounded to 128 sessions with 256 cached results each. State is process-local; restarting or routing to another worker resets accommodation. Use sticky routing or shared storage if continuity across workers is required.

## Extend

Add an exercise module with `measure(rep_frames, calibration_frames, camera_view)` returning `{issue_id: score}` or `None` for insufficient data, plus a response tuple for each issue. Register it through `FeedbackEngine.register(exercise_id, measure, responses)`. The classifier, segmentation, and frontend must also support the new exercise. No changes to ranking or accommodation are needed.

Run tests from the repository root:

```powershell
form-analysis-model/.venv/Scripts/python.exe -m pytest form-analysis-heuristic/tests -q
```
