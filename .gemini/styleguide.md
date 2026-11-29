# Review style

- One or two sentences per comment. No praise, summaries, or restating the diff.
- Only flag bugs, security issues, data loss, broken tests, or violations of the rules below.
- Skip style nits, naming preferences, and "add docs" suggestions.
- Include a code suggestion when the fix is small.

# Project rules

## Privacy and safety
- Video never leaves the device; only pose landmarks are sent.
- No patient data in URLs, logs, or the audit log (ids only, never health details).
- `participant_id` is random, never a user id or email.
- No secrets committed; the OpenAI key never goes in a `VITE_` variable.
- "I feel unwell" must always work; a failed alert never fails the report.
- Safety messages outrank form messages, which outrank encouragement.

## Backend (`backend/`)
- Every endpoint touching patient data checks role and care-team access.
- A model change needs an Alembic migration.
- The audit log and clinician notes are never edited or deleted.
- Plan changes never rewrite past results.
- Exercises stay locked until a clinician approves a baseline.

## Form analysis
- Pose math uses MediaPipe world coordinates, never image pixels.
- Never invent a correction the checks didn't find.
- New exercises register through `FeedbackEngine.register`, not by editing ranking or accommodation.

## Frontend (`frontend/`)
- Patient UI: 48px+ tap targets, 7:1 contrast for body text, meaning never carried by colour or sound alone.
- Patient wording is plain (grade 6) and says what to do ("Stand tall").
- Mock data must be obviously fictional.
- Browser `@mediapipe/tasks-vision` and Python `mediapipe` versions stay in sync.

## Data and infra (`data_pipeline/`, `infra/`)
- These are mid-refactor: don't flag moved files, renamed paths, or structure; only flag real bugs.
- Pose data must follow `data_pipeline/diagrams/data-schema.dbml`, normalized to world coordinates.
