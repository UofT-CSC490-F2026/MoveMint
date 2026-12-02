# Live form feedback

How this part of the web app behaves. Running it, the structure and the tests: [frontend/README.md](../../frontend/README.md).

The home camera session (every camera exercise) sends temporary pose snapshots to the real authenticated
`POST /api/coaching` endpoint while exercising. It detects returned attempts independently of the
full-depth rep counter, so shallow attempts can receive coaching. One request is active at a time;
only the newest pending attempt is kept. The active request's classification and corrective cue are
retained while a retry waits. Completed, validated cues appear in the large status panel
and are spoken immediately using the existing browser fallback. Counts and safety prompts retain
priority. Pausing, stopping, feeling unwell, changing screens, or losing tracking cancels or discards
late feedback. The browser allows 60 seconds for the initial classification, followed by a separate
45 seconds for optional generated coaching. A slow or failed coaching cue does not invalidate a
classification or display a form-checking outage. A classification timeout keeps unchecked attempts
on hold and reports that movement checking took too long.

With mocks disabled, home camera progress advances only when the backend classifies an attempt
as correct with no review flag. Detecting a stand-up does not increment the target or show a green
success. Incorrect attempts hold the count and display a persistent issue indicator; recording and
assessment continue so a later correct attempt can clear the hold and add one rep. Pause/resume does
not bypass the hold. Reference, unassessable, and unavailable results do not count as successes.
When there is no approved reference recording, the initial reference attempts are explicitly shown
as learning movements and do not count toward the target. Clinic baseline capture and mock mode keep
their local movement counters.

Use `VITE_USE_MOCKS=false`, sign in, and run `backend/` on port 8000. The backend needs the committed models
and three eligible reference reps. With `FORM_FEEDBACK_MODE=heuristic` (set in `backend/.env.example` and the Docker images; unset means `llm`) cues come
from the geometric checks in `form-analysis-heuristic/`; generated wording needs a server-side
`OPENAI_API_KEY` (see `backend/README.md`). Mock mode sends no poses and invents no form feedback. The clinician's
baseline recording screen remains a recording flow; live home coaching is enabled by `Session.jsx`.
The full-quality final recording still uploads when the set ends. Delivered cues and their latency
are saved in `liveSummary.coaching`. In the real home flow, model/network failures hold checked
progress; the camera, Stop, Pause, unwell control, and option to count by tapping remain available.
