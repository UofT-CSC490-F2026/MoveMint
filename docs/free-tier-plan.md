# Free tier plan

A free account anyone can make without a referral code, with heuristic-only coaching and a cautious
starter plan, that can later join a clinician. Phases are numbered by topic; **Order** at the end says
what ships when.

## Phase 1: Backend

Steps 1–8 are done (`backend/tests/test_free_tier.py`); step 9 comes after Phase 3.

1. **Sign-up without a code (done).** `POST /api/patients/self` in `accounts.py` creates the `User` and a
   `Patient` with `tier="free"`, `clinician_id=None` and no care team. A red flag is refused
   (422 `see_doctor_first`) even though the app never sends one.
2. **Migration `0023_free_tier.py` (done):** `patients.tier`, `self_check`, `training_consent` (default
   false), `history_shared_from` (for step 9), and the `self_guided` baseline method.
3. **Tier is stored (done).** Changed from "derived from the care team": existing patients with no care-team
   rows (older data, a deleted clinician) would have silently become free and unlocked. Stored, every
   existing patient is `care_team`, and a missing care team fails safe: locked. Only the free sign-up sets
   `free`; redeeming a code sets `care_team`. `GET /api/me` returns `tier` and `trainingConsent`.
4. **No lock for free users (done).** Through baselines, not special cases: each starter-plan exercise gets a
   `self_guided` baseline, so saving results, Today, reminders and adherence (which all check baselines)
   just work. Free users can't add exercises, so `require_baseline`'s wording never reaches them.
5. **Heuristic-only coaching (done).** `coaching_references` (`baselines.py`) gives free users `[]`: no
   reference sessions, so the analysis reports `assessment_basis="heuristic_without_baseline"` (the existing
   basis for fewer than 3 references; `heuristic_only` already means the whole model is in heuristic mode).
   This also stops free users getting their own earlier sessions as "chronological" references, which is
   what an empty list of approved baselines meant before.
6. **Starter plan (done).** `self_guided.py`:
   - a fall in the last year, a walker or cane, or not standing up from a chair without hands → arm raises
     `seated` (tap-to-count: the camera doesn't follow seated arm raises), 5 reps
   - otherwise arm raises `standing`, 8 reps
   - side leg raises **always** `standing_with_support` (changed: no clinician has seen their balance), and
     sit to stand, at the same reps
7. **Unwell alerts (done).** No code change needed; tested that a free user's alert goes to the emergency
   contact only. The wording is Phase 3.
8. **Training consent (done, as storage).** `training_consent` is saved at sign-up and changed with
   `PUT /api/me/training-consent` (audit-logged). **Nothing trains on app sessions today:** model training
   uses the public datasets only, and the `frontend` pipeline builds per-person inference data. Whatever
   first trains on app sessions must leave out free users without consent.
9. **Joining a clinician (after Phase 3).** `redeem_code` already sets `tier="care_team"` and keeps the
   starter plan and its `self_guided` baselines (so those exercises stay unlocked; the clinician sees "Doing
   it on their own before joining you"). Still to do:
   - take `share_history: bool`, recorded in the audit log **and enforced**: "Start fresh" sets
     `history_shared_from` to today, and the clinician's history, trends and session lists filter by it.

## Phase 2: Infra

1. **SES production access: request it now.** AWS takes days, and until then sign-up email only reaches
   verified inboxes.
2. **Abuse protection (done).** No API Gateway (the API is EC2 behind CloudFront), and no WAF (about
   $6+/month): `POST /api/patients/self` allows 10 sign-ups an hour per address, in memory
   (`app/ratelimit.py`; reliable while the API is one worker on one server). Cognito's own SignUp, which
   sends the verification email, relies on Cognito's built-in limits.
3. **Cognito allowlist (done, switched off).** Kept, with a switch: `app_open_sign_up = true` lets anyone sign
   up (`infra/modules/app/cognito_allowlist/handler.py`, tested in `test_cognito_allowlist.py`). Default
   `false`. Turn it on only once SES production access is granted (`infra/DEPLOYMENT.md`, Who is in the app);
   back to invite-only is one apply.

## Phase 3: Sign-up and settings (patient frontend) — done

Tests: `test/freeAccount.test.jsx` (the whole flow in mock mode), `test/joinFlow.test.js`, and the free
screens in `test/a11y.test.jsx`.

1. **Welcome:** "Create a free account" (`/join?flow=free`) is the main action for new people, with "I have a
   code from my care team" under it. How it works, Help and Sign in offer both.
2. **Join flow** (`lib/joinFlow.js`, `pages/Join.jsx`): changed to **screen first**:
   `FREE_ACCOUNT_STEPS = ["redFlags", "fallen", "aid", "chairStand", "name", "born", "trainingConsent", "email", "verify"]`,
   so someone who should see their doctor stops before any account is made. The chair question is answered
   from experience ("Don't try it now"), never as a test done alone. The flow stays in the address
   (`?flow=free`); "I don't have a code" on the code screen switches to it, and someone signed in without an
   account yet (`needsCode`) skips the email steps.
3. **Self-check screens** (`components/join/steps.jsx`): one Yes/No per screen, big buttons with
   `aria-pressed`. A red flag goes to `SeeDoctorFirst.jsx`: talk to your doctor, with "I have a code from
   my care team", "Change my answer" and Help.
4. **Training consent:** asked at sign-up (default No); free accounts change it in Settings > Privacy
   (`TrainingConsentSection.jsx`). Joining with a code doesn't ask.
5. **AuthContext:** `user.tier` and `user.trainingConsent`; `useHasCareTeam()` (false only for a free
   account, true outside the provider) words every screen; `finishFreeSignUp`, `updateUser`.
6. **Care team section:** with nobody, "Nobody else sees your exercises or progress" and **Add my
   clinician** (`/settings/add-clinician`, `JoinCareTeam` with a typed code). Until step 9 its wording says
   the clinician will see what they've done so far, which is true today; "Share my history" / "Start fresh"
   comes with step 9, so the screen never offers a choice the server doesn't keep.
7. **Wording:** free versions in the fall paragraph and checkbox of `SafetyCheck`, `FallCheckIn` (spoken
   and on screen: "If you do not answer, no one will be told" when nobody would be), `FallReport`, `Unwell`,
   `CameraSetup`, `Summary`, Today's "all done", `PlanChanged` ("MoveMint chose your exercises from your
   answers"), `YourInformation` and `DeleteAccount`. `copy/safety.js` needed no change. Locked exercises and
   paused programmes can't happen to a free account, so their wording stays.
8. **Clinicians:** a free account's first plan shows in the plan history as "Starter plan from their sign-up
   answers" (`starter` in the plan history), not "A former clinician".
9. **Mocks:** June (`june@example.com`) is a free account; a mock free sign-up gets the starter plan; mock
   unwell and fall answers tell no clinician for a free account.

## Phase 4: Ads during rests (to confirm with the team first)

The rest screen is where an older adult catches their breath and decides whether they feel unwell; even
house ads there cut against the calm, low-load design. Confirm with the instructor and team that ads
belong in this project before building them. If they do:

1. An `<AdSlot>` in `RestBetweenSets.jsx`, shown only when `user.tier === "free"` and it isn't their first
   session.
2. Below the countdown, never covering "I'm ready", Pause, Stop or "I feel unwell". No sound. Labelled
   "Advertisement". Never delays anything: "I'm ready" and the raise-one-hand gesture keep working.
3. House ads only: first-party, curated, no third-party scripts on a page where the camera is on; CSP
   stays strict. **Never chosen from health data** (the exercise just done, self-check answers).
4. **Tests:** ads appear only for the free tier; Ready, Stop and Unwell still work while one shows.

## Phase 5: Exercise demos ("How to do it") — done

- GIFs in `frontend/public/exercises/` with a `.png` still frame each. Pictures are **mirror images**: the
  `left` picture moves the limb on the left of the picture, matching the mirrored camera view.
- `demo` and `instructionsByPosition` in `exercises/*.json`, the schema and `backend/app/exercises.py`.
- Session steps: Safety check → How to do it → Camera setup → Exercise → Summary, with How to do it again
  before the second side's first set. Pause/Play, a still frame for reduced motion, alt text per side.
- "Chair" → "sturdy support" for side leg raises (instructions, camera setup wording and picture label,
  hold and help text, safety card). Sit to stand keeps "chair".

Still to do in Phase 5:

- **Missing GIFs:** arm raises seated, arm raises holding a support, side leg raises with a chair as the
  support. Until they exist the closest GIF shows and `instructionsByPosition` covers the difference.

## Order

1. Phase 5 (done) and **request SES production access** (Phase 2.1).
2. Phase 1 steps 1–8 and Phase 2.2 (done).
3. Phase 3 and the Phase 2.3 switch (done). Turn the switch on once SES production access is granted.
4. Phase 1 step 9 (joining a clinician).
5. Phase 4 (ads) last, if the team agrees.
