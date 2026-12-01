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
3. **Cognito allowlist:** relax or remove the PreSignUp allowlist in
   `infra/modules/app/cognito_allowlist/handler.py` and update `test_cognito_allowlist.py`, **when Phase 3
   ships**, not before, so strangers can't sign up into a half-built flow.

## Phase 3: Sign-up and settings (patient frontend)

1. **Welcome.jsx:** "Create a free account" is the main button, with "I have a code from my care team" next
   to it. Reword "Get your code" in HowItWorks.
2. **lib/joinFlow.js:**
   `FREE_ACCOUNT_STEPS = ["name", "born", "email", "verify", "redFlags", "fallen", "aid", "chairStand", "trainingConsent"]`.
   `redFlags` comes **first** among the self-check steps: someone with chest pain or dizziness must be
   screened out before the chair-stand question asks them to try a physical test. `Join.jsx` picks it
   from `?flow=free`; `finish()` calls the new endpoint.
3. **Self-check screens** in `components/join/steps.jsx`: one yes/no per screen with big buttons. A red-flag
   answer goes to a "check with your doctor first" screen.
4. **Training consent screen:** plain-language opt-in, default off, changeable in Settings.
5. **AuthContext.jsx:** a free user counts as `signedIn`, and `user.tier` is available to every screen.
6. **CareTeamSection.jsx:** in place of "no care team yet", an "Add my clinician" button. It runs the
   code-only flow, then asks "Share my exercise history" or "Start fresh from today".
7. **Wording that assumes a care team:** free-tier versions in `copy/safety.js`, `Unwell.jsx`,
   `Summary.jsx`, `Today.jsx`, `Progress.jsx`, the `FallReport` in `Session.jsx` ("saved for your care
   team"), the fall paragraph in `SafetyCheck.jsx` ("try to notify your care team"), `CameraSetup.jsx`
   ("joint positions are sent to your care team") and `NotIntroduced`. Nothing may say "your care team will
   be told" when nobody will be. `copy/safety.js` changes go through the team, as its header says.
8. **Mocks:** a free account in `mocks/accounts.js`.
9. **Tests:** `joinFlow.test.js`, `auth.test.jsx`, `routes.test.jsx`, `safetyCopy.test.jsx`,
   `settings.test.jsx`.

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
3. Phase 3, then Phase 2.3 (open the Cognito allowlist).
4. Phase 1 step 9 (joining a clinician).
5. Phase 4 (ads) last, if the team agrees.
