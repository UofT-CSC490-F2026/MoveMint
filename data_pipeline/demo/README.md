# Capture demo (React + Python backend)

The research prototype the app's camera path grew from; the app itself is `frontend/` + `backend/`
([root README](../../README.md)). Kept as a developer tool for replaying saved sessions and comparing
models and feedback wording offline.

A demo of the app's capture path: the browser runs MediaPipe pose (`@mediapipe/tasks-vision` 1.1.1,
same release as the Python `mediapipe==1.1.1`), posts landmarks only (no video), and the backend runs
the frontend pipeline (`data_pipeline/frontend.py`): land → silver → inference gold.

```powershell
form-analysis-model/.venv/Scripts/python.exe -m data_pipeline.demo.server  # http://127.0.0.1:8490
# In a separate terminal:
cd data_pipeline/demo/frontend
npm.cmd run dev                         # app on http://localhost:5173 (proxies /api)
```

Open http://localhost:5173 in Chrome or Edge, then:
1. **Start camera**. The model loads from Google's CDN, so the first load needs internet.
2. **Start session**. A 5 s countdown starts. Stand facing the camera with your whole body in view.
3. Stand still for the 3 s **calibration**.
   This records a standing window; calibration is validated by the backend after
   upload. Entering the exercise phase does not mean calibration has passed.
4. Do at least four sit-to-stands. The first three usable movement reps are reserved
   as references; later reps receive form assessments.
5. Press **Stop & upload**.

The results panel shows each stage: silver frame counts, calibration status and tilt, and the
auto-segmented reps with their features and baseline ratios. It also shows a rough live rep count
from the browser for comparison.

Outputs go to the `FRONTEND_*` locations in `data_pipeline/envs/.env.configs.local` (`data/frontend/`, Git-ignored).
Each response is also saved to `data/frontend/debug/<session_id>.json`. **Download last payload**
saves the exact JSON that was posted, so a session can be replayed with
`python -m data_pipeline.frontend run <file>`.

Each upload processes new or changed recordings and reuses cached measurements
for that participant's active history since their last reference reset (or all
sessions if never reset). The response
describes the new session. The existing pipeline baseline remains in the metrics
panel; form-model references are selected separately as described below.

## Form assessments and AI feedback

### Replay the camera log in the browser with GPT feedback

Start the Python backend and this demo's Vite frontend using the commands at the
top of this README, then open **http://localhost:5173**. In **Camera log**, choose
a saved capture for the entered Participant ID and click **Replay & get feedback**.
Leave **Generate AI feedback** checked. No camera is needed. Replay automatically
uses `artifacts/movement-v2-final/model.joblib`, even when live capture uses the
original model. GPT uses the existing backend `.env` configuration.

For the saved `demo-user` logs, replay session **4c0bdafd** with the default
**0.5** joint threshold. When a rep has no usable thresholded findings, replay
instead sends up to six observed reference comparisons to GPT, including for
correct-like reps. The UI displays **Coaching feedback** as one or two brief
sentences with the most useful practice cues. Exercise context is included in
the request; numerical values, calibration wording and per-feature explanations
are excluded from the displayed coaching. **Movement details** can be expanded
for the underlying measurements and replay interpretation.
Classification and joint flags are unchanged. A rep without usable reference
comparisons still receives local feedback; insufficient-data/reference reps are
not sent. This fallback applies only to browser replay, not ordinary capture or
the prediction CLI. Rep 2 of `4c0bdafd` was successfully tested with a live GPT
request; its response is saved locally at
`form-analysis-model/artifacts/replay-gpt-check/result.json`.

The replay returns classifier results first, then the frontend requests GPT text
and updates the existing movement-feedback cards. Every replay gets a fresh ID
so you can retry feedback after changing configuration. Original capture files
and live reference-reset state remain intact. Replay references come from saved
captures up to the selected session, for the same participant and camera view;
live reset exclusions do not apply. Outputs, including completed feedback, are
saved to `data/frontend/replays/<replay-id>/summary.json`.

API: `GET /api/camera-logs?participant_id=demo-user` lists capture metadata;
`POST /api/replays?joint_flag_threshold=0.5&llm=true` accepts
`{"participant_id":"demo-user","session_id":"<saved-id>"}` and returns a
fresh replay result with `feedback_mode: "observed_measurements"` on assessed reps.
Its new `session_id` is used with `POST /api/feedback`.
Replay only accepts existing capture IDs, not arbitrary file paths.
Replay does not select a separate prompt: all feedback uses the same general
coaching instructions with exercise context supplied as input.

An experimental expanded model is available with 33 inputs (standing posture,
separate leg signals, timing/smoothness, lateral lean, foot setup, and arm/heel
measurements). To try it, start the backend with:

```powershell
form-analysis-model/.venv/Scripts/python.exe -m data_pipeline.demo.server --form-model form-analysis-model/artifacts/movement-v2-final/model.joblib
```

The default stays the smaller model: the expanded one flagged correct webcam test
reps, and its training data has no heel/toe landmarks for heel-lift or foot-angle
checks, so it remains an experiment. Flags explain a binary decision; they are not
mistake diagnoses.

Replay saved landmark sessions without a camera or GPT requests:

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/replay.py data/frontend/landing/demo-user
```

Replay defaults to the expanded model and creates a fresh directory under
`form-analysis-model/artifacts/replay-runs/`. It writes session summaries,
movement measurements/events, and `inputs/<session-id>/rep-<index>.json` files
usable with `predict.py`. Supply original landmark payloads, not old per-rep
summaries. References are selected from the supplied sessions, separately per
participant/view, without applying live reference-reset exclusions. Replay
outputs and references are isolated from the live demo. The checked run in
`artifacts/replay-expanded-v2` assessed 15 reps from 14 saved sessions, reserved
six references and rejected nine reps for insufficient data. See the
[expanded-model instructions](../../form-analysis-model/README.md#expanded-movement-candidate-november-22-2026)
for training, interpretation and limitations.

The capture results now include a form assessment for each rep: reference rep,
correct-like, flagged, or insufficient data. Flagged reps show joint names,
compound joint groups and measured differences from their references. The
**Joint flag threshold** control adjusts which adverse feature contributions are
shown; its default is 0.5 log-odds contribution units, separate from the model's
probability threshold. It applies to the next upload.

Keep **Generate AI feedback** enabled to add plain-language explanations after
assessment. Classifier results appear first while AI text loads. The Python
backend calls GPT and reads `form-analysis-model/.env`; the browser never receives
the API key. Missing credentials or API errors appear beside the affected rep,
while measurements and deterministic descriptions stay available. Disable the
checkbox for assessments without GPT requests.

Use **Reset participant references** beside Participant ID to discard that
participant's reference set across all camera views. Their recordings, historical
results and other participants' references remain intact. The next three usable
movement reps become new references. Reset state is saved locally in
`data/frontend/reference-resets.json` and survives backend restarts. Earlier
sessions are excluded from subsequent processing runs for that participant.
The button is disabled while recording or uploading, and successful reset clears
the displayed result so an old assessment cannot be mistaken for a new one.

Setup from the repository root, for a fresh environment:

```powershell
python -m venv form-analysis-model/.venv
form-analysis-model/.venv/Scripts/python.exe -m pip install -r form-analysis-model/requirements.txt -r form-analysis-model/requirements-llm.txt
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/train.py --output form-analysis-model/artifacts/my-run  # the default kinecal-v4 recipe (needs a movement sidecar)
form-analysis-model/.venv/Scripts/python.exe -m data_pipeline.demo.server --form-model form-analysis-model/artifacts/my-run/model.joblib
```

The existing local setup already has dependencies and a trained model. By default,
the backend loads `form-analysis-model/artifacts/kinecal-v4/model.joblib` once at
startup. `--form-model` selects another trusted candidate. Restart the backend to
load a replacement model. See the [model README](../../form-analysis-model/README.md)
for training and GPT configuration. A missing model or ML dependency leaves the
capture pipeline available and shows an assessment-unavailable message.

There are two different calibration steps:

- The three-second **standing calibration** checks visibility, posture and tilt.
- The first three **usable movement reps** with successful camera calibration,
  belonging to the same participant and camera view, form the classifier reference.
  References are ordered by session capture time, then rep start time, and are
  excluded from scoring. They can span sessions; changing participant ID or
  camera view starts a separate reference set. Use a new participant ID when
  camera setup or the person changes. The demo does not verify reference form.

Assessment uses full-precision gold features. The displayed metrics are rounded.
Reference selection in the demo follows acquisition time, while offline training
uses filename order as its chronology proxy. Explanations describe differences
from the person's references, not a causal joint.

API additions:

- `GET /api/health`: model readiness and public assessment settings.
- `POST /api/sessions?joint_flag_threshold=0.5&llm=true`: the existing landmark
  payload. The response includes `form_analysis` and `reps[].assessment`.
- `POST /api/feedback` with `{"session_id":"..."}`: generate pending explanations
  only for predictions stored by this server; returns the updated full session.
  Successful and failed feedback results are cached for the lifetime of the
  server, preventing duplicate API calls. Re-upload a new session to try again
  after fixing configuration. Independent sessions share three bounded feedback
  workers; a per-session job prevents duplicate requests from generating twice.
- `POST /api/feedback?stream=true` with the same body: newline-delimited JSON
  events (`snapshot`, `rep_feedback`, `complete`, and keepalive `heartbeat`). Each
  rep event contains its `rep_index` and complete validated/local/error feedback.
  No unvalidated model tokens are published. A disconnected subscriber does not
  cancel the job; another request can replay its progress or get its final JSON.
- `POST /api/references/reset` with `{"participant_id":"demo-user"}`: reset the
  participant entered in the form, across all views, without deleting recordings.

The frontend automatically streams feedback after a successful upload, showing
each completed rep without waiting for the other requests. Credentials stay on the backend,
and debug JSON is updated with the final feedback. Existing history is scoped to
the running server. GPT is never called while capturing video.

## Feedback latency and measurement caching

The backend shares reusable OpenAI clients across requests, keyed by feedback
configuration. Clients and worker threads close with the server. Local outcomes
still require no API key or SDK. The existing grounding checks and bounded
validation retry remain active. Feedback is not reused across different reps.

The persistent `.processing-cache` next to the gold directory stores each
recording's cleaned measurements, including full-precision raw features before
gold float32 serialization. Cache keys hash the source contents, path and pipeline
code. New or modified recordings and changed pipeline versions are measured again;
unchanged recordings survive server restarts without repeating pose cleaning or
feature extraction. Small gold tables and baselines are rebuilt from the active
history. Reference selection is recalculated, so resets, view scoping and
earlier-dated uploads cannot freeze an obsolete reference set. Replays use their
own active history and gold output without changing live `LATEST` or reset state.

`timings_s` includes processing queue, cache lookup, silver, gold, assessment,
processing total, time until the first feedback result and feedback total.
`processing_cache` records hit/miss counts and its processing-version hash.
Each feedback result's `telemetry` records worker queue/execution time, API-call
durations, validation durations, grounding retries, HTTP attempts/statuses and
transport retries. HTTP timing ends when response headers arrive; API-call time
also includes body reading and SDK retry/backoff. No bodies or credentials are
recorded in telemetry. The browser attaches `client_timings_s` for request-to-first
feedback and stop/upload-to-first/complete feedback; these browser timings are
local to the displayed result, while server timings are saved in debug JSON.

Checks (from the repository root):

```powershell
form-analysis-model/.venv/Scripts/python.exe -m unittest discover -s form-analysis-model/tests -q
cd data_pipeline/demo/frontend
npm.cmd test
npm.cmd run build
```

Tests cover streaming before slow requests finish, session isolation, concurrency
bounds, duplicate requests, client reuse, retry telemetry, UTF-8 chunk boundaries,
unchanged batch/incremental gold values, persistent cache reuse, source/version
invalidation and reference resets. SDK tests use an in-memory transport, not live
GPT. Capture remains post-upload; this does not add coaching during recording.
