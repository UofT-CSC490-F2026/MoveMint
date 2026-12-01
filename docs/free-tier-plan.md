# Free tier plan

A free account anyone can make without a referral code, with heuristic-only coaching and a cautious
starter plan, that can later join a clinician. Phases are numbered by topic; **Order** at the end says
what ships when.

## Phase 1: Backend

1. **Sign-up without a code.** `POST /api/patients/self` in `accounts.py` creates the `User` and a `Patient`
   with `clinician_id=None` and no `CareTeamMember` rows, from the Cognito-verified email.
2. **Migration `0023_free_tier.py`:** `patients.training_consent` (default false), `patients.self_check`
   (JSON answers), `patients.history_shared_from` (date or null, see step 9).
3. **Tier is derived, not stored.** `tier = "care_team"` when the patient has a main `CareTeamMember`, else
   `"free"`, in one helper in `access.py`. A stored column would drift: a clinician leaving
   (`clinic_api.py` removes their care-team rows) would leave a `care_team` patient with no care team.
   Add `tier` to `me_view()`.
4. **No lock for free users.** `require_baseline` and the `locked` status in `get_today` skip the check when
   the tier is free. `require_baseline`'s message ("Your care team will show you this exercise first.")
   gets a free-tier version.
5. **Heuristic-only coaching.** In `live_inference.py` / `coaching.py`, free users get no reference sessions
   and `assessment_basis="heuristic_only"`. Saved results record the basis too.
6. **Starter plan.** A new `self_guided.py` turns the self-check answers into `PlanItem`s:
   - walker or cane, or a fall in the last year → `standing_with_support`, and `seated` for arm raises.
     Seated arm raises are **tap-to-count**: `arm_abduction.json` `camera.positions` has no `seated`.
     That's intended; the Today card and summary must not promise camera coaching for it.
   - otherwise → `standing`
   - low targets in every case
   - a red-flag answer → no plan, only "please check with a doctor"
7. **Unwell alerts.** `queue_unwell_alerts` (`notify.py`) already emails the clinician only when
   `patient.clinician_id` is set, so no code change: add a test that a free user's alert goes to the
   emergency contact only. The work is the wording (Phase 3).
8. **Training consent.** Free users' sessions go into `pipeline_baseline_sessions` and the gold pipeline
   **only when `training_consent` is true**, whatever their `assessment_basis` (that says how a session
   was scored, not whether the person agreed to share it). The question is asked in sign-up (Phase 3).
9. **Joining a clinician.** Extend `redeem_code` (`accounts.py`):
   - takes `share_history: bool`, recorded in the audit log **and enforced**: "Start fresh" sets
     `history_shared_from` to today, and the clinician's history, trends and session lists filter by it.
   - keeps the starter plan until the clinician edits it
   - exercises already in the plan get a `carried_over` baseline so they stay unlocked; anything new the
     clinician adds needs a clinic baseline as usual
10. **Tests:** `test_accounts.py`, `test_patient_api.py`, `test_alerts.py`, `test_live_coaching.py`,
    `test_baselines.py`, `test_migrations.py`, plus the clinician history filter.

## Phase 2: Infra

1. **SES production access: request it now.** AWS takes days, and until then sign-up email only reaches
   verified inboxes.
2. **Abuse protection:** rate limiting on sign-up (API Gateway throttling or a WAF rule).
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
2. Phase 1 steps 1–8, with Phase 2.2. Step 8 (training consent) must be in before any free user exists,
   or their sessions reach the training data.
3. Phase 3, then Phase 2.3 (open the Cognito allowlist).
4. Phase 1 step 9 (joining a clinician).
5. Phase 4 (ads) last, if the team agrees.
