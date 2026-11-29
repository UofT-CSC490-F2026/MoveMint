# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

React + Vite, JSX (no TypeScript), Tailwind CSS. Chosen by the team to match the existing capture demo (`data_pipeline/demo/frontend`, React 18 + Vite). Browser pose estimation uses `@mediapipe/tasks-vision` 1.1.1, kept in sync with the Python `mediapipe==1.1.1`. The new app lives in `frontend/` at the repo root; the demo stays as a reference.

Frontend-first: anything the backend does not yet provide is served from a mock API layer that matches the real contract where one exists (`POST /api/sessions`, payload_version "1", see `data_pipeline/README.md`).

## Users

1. **Older adults (patients).** Doing the Otago Exercise Programme (fall-prevention strength, balance and mobility exercises) at home, referred by their healthcare professional. Many have reduced vision, hearing, dexterity or memory and low confidence with technology. They exercise standing or holding a chair, two to three metres from a **laptop or desktop webcam**, so they mostly cannot touch the screen mid-exercise.
2. **Clinicians.** Family doctors, physiotherapists and other healthcare professionals on desktop or tablet. They triage many patients quickly, assign and progress exercise plans, issue referral codes, and need to trust the data. Each works in one clinic; the clinic's **heads** (also treating clinicians) invite colleagues and decide each patient's care team.

Family members and caregivers are a confirmed future audience (fall alerts, setup help, progress) but **out of scope for the current frontend**. Do not build caregiver screens yet; a patient can still name an emergency contact.

## Product Purpose

Help older adults do preventative exercise safely and correctly at home, with real-time form feedback, repetition counting and spoken coaching from their webcam, and give clinicians reliable progress data so they can monitor adherence and adjust plans without a clinic visit. Success: patients keep exercising with good form, and clinicians can spot who needs attention at a glance.

## Positioning

Camera-based coaching that runs pose estimation in the patient's own browser and sends only body landmarks, never video. Each person is compared with their own baseline (their first usable reps), not a generic ideal, and the programme is prescribed and monitored by the patient's own clinician through a referral code.

## Operating Context

- Patient entry is by a referral code from their clinician.
- Clinician entry is by an emailed invitation: MoveMint sets up each clinic and invites its first head; heads invite the rest. Clinicians sign up themselves with the invited email.
- Each patient has a care team in their clinic: one main clinician (full access, gets "I feel unwell" emails) and others with full or view-only access. Clinicians see only their care-team patients; heads see the whole clinic but join a care team before changing anything. Patients see their care team by first name.
- A session: safety check → positioning guide ("Find your spot", full screen) → 5 s count-in → 3 s standing calibration → exercise → stop → summary (where a miscount can be corrected with − and +). Between sets: rest (a raised hand or "I'm ready" ends it) → positioning guide again → count-in. The browser posts the landmark payload; the backend runs land → silver → gold and returns calibration status, auto-segmented reps with features, and ratios to the person's baseline.
- A trained correct/incorrect rep model exists (logistic regression, exported as plain JSON by `a2-final:a2/models/export.py`) but is not yet called by the server.
- Clinicians work from a patient list sorted by need for attention, patient detail with trends, plan assignment and referral code management. Heads also have a Team page (members, roles, invitations, removing someone).

## Capabilities and Constraints

- **Exercises:** sit-to-stand is the only exercise supported end to end today. The exercise model must be data-driven (an exercise registry with id, name, type such as reps or hold, per-side flag, instructions and demo media) so more Otago exercises can be added without rewriting screens.
- **Backend today:** FastAPI with Postgres and Cognito sign-in (email codes, no passwords): accounts and roles, clinics and care teams, referral codes and invitations, plans and prescriptions, results and adherence, baselines, unwell alerts, reminders, notes and the audit log (see `backend/README.md`). Fall detection isn't built; the frontend's mock mode still works without a backend.
- **Privacy:** video never leaves the device. Patient data is health information: role-based access, no patient data in URLs, session timeout with warning, visible camera-on indicator.
- **Fall detection:** planned stretch feature; design for it, mock it.
- University project (UofT CSC490); undecided: deployment target for the frontend, final product name usage and logo.

## Brand Commitments

Name: **MoveMint**. No logo, colours or typography exist yet. The team wants guidance to create a visual identity designed for older adults; that work belongs to the visual-world step, not this record.

Voice: plain, warm, calm and direct. Grade 6 reading level for patients; everyday words ("Start exercise", not "Initiate session"); corrections framed as what to do ("Stand tall"), positive first, never alarming.

## Evidence on Hand

- Working capture demo: `data_pipeline/demo/frontend` (camera, calibration, live rep count, upload) and `data_pipeline/demo/server.py`.
- Sample session payloads: `data/frontend/landing/demo-user/*.json`.
- Model reports and cards: `a2-final:a2/models/reports/`, `a2-final:a2/models/registry/`.
- Schemas: `data_pipeline/diagrams/schema-overview.md`, `data-schema.dbml`, `gold_schema.dbml`.
- No real patients, testimonials, clinical outcomes or partner organisations exist. Do not fabricate them; mock data must be obviously fictional.

## Product Principles

1. **Safety before everything.** Pause and "I feel unwell" are always on screen; Stop is one press away on the Pause screen, and raising a hand above the head stops hands-free; an "I feel unwell" path exists on every exercise screen; safety messages outrank form messages, which outrank encouragement.
2. **Design for the least confident user.** One obvious action per screen, plain words, no gesture-only or timed interactions, always a way back and a way to get help.
3. **Readable from across the room.** Session screens are hands-free and glanceable at two to three metres: the camera fills the screen and the count and message sit in the corners. Every message is spoken, and shown unless the patient hides words on screen in Settings (never while sound is off, and never safety messages).
4. **Honest data.** Clinicians see freshness, gaps and the limits of computer-vision scores; nothing is silently interpolated.
5. **Built to grow.** Exercises, plans and roles are data, so adding exercises or the caregiver audience later does not mean redesigning screens.

## Accessibility & Inclusion

- WCAG 2.2 AA minimum; AAA contrast (7:1) for patient body text and controls.
- Patient UI: 18–20px+ body text, 48px minimum (prefer 56–64px) tap targets, works at 200% zoom, high-contrast mode, respects prefers-reduced-motion, meaning never carried by colour or sound alone, screen-reader labels and live regions for changing content.
- Clinician UI: WCAG 2.2 AA, 14–16px body acceptable, charts with accessible data tables, no red/green-only encoding.
- Detailed rules live in the team's skills: `senior-accessible-ui`, `exercise-feedback-ux`, `clinician-dashboard-ux`.
