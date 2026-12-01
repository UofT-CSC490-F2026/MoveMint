# Frontend refactor plan

Status: proposal, 2026-11-30. From a review of `frontend/` (about 24k lines in `src/` and `test/`).
Nothing here has been changed yet. Tick items off as they land, and add new ones under the right section.

Baseline: `npm test` passes, 35 test files, 366 tests (1 skipped). A production build is one
750 KB JS chunk (220 KB gzipped).

What's already good and worth keeping: the comments explain why, the API layer is centralized,
and accessibility is taken seriously (focus management, live regions, an axe test).

The frontend is deployed (CloudFront + S3, `infra/modules/app/web.tf`, release step B in
`infra/DEPLOYMENT.md`), so a mistake here reaches production. See "Deployment" in section 9.

## Order of work

Sections below are grouped by topic; this is the order to do them in. Each phase builds on the one
before. Items within a phase are independent and can go in parallel PRs.

0. **Before starting:** settle the open decisions in section 9 (React 19, `useLoad` vs. TanStack
   Query, minimum browsers 9.10) and fill in who's taking what.
1. **Safety net, no logic changes.** 1.2 (run the skipped test), 1.1 + 9.6 (ESLint, Prettier), 1.3
   (build check), `localStorage.clear()` in `test/setup.js` (from 8.1), 5.3 (`checkJs`) and the import
   alias (7.3), 8.3 + 9.12 (`contactChannel` test, coverage), 9.18 (upload contract test), 9.14
   (bundle baseline). Done 2026-11-30, except the Prettier formatting pass (9.6).
2. **Small fixes.** 2.2, 2.3, 2.5, 2.4, 2.6 with 9.7. Done 2026-11-30, except 9.7's backend endpoint.
   9.1 moved to phase 3: the API functions get a `signal` together with `useLoad`.
3. **Foundations.** 3.9 with 9.2 and 9.9, then 3.8, then 2.7 (needs 3.8). Also 3.2, 9.1 with 3.3 (fixes 2.1),
   3.4, 7.4. Done 2026-11-30. `useAction` (3.4) is used in Team's invite form so far; the other forms move
   to it as their files are split in phase 7.
4. **API split.** 3.1 with 5.2. Confirm the 1.3 check passes on a build with no mock code. Done 2026-11-30:
   a real-API build has no mock data, mock or dev sign-in, or demo hints, and `check:bundle` fails if any come back.
5. **File moves, one PR, no logic changes.** 7.3, 7.5. Merge it quickly and tell the team. Done 2026-11-30.
   Two follow-ups from 7.3 and 7.5 are logic changes, so they moved to phase 7: the camera handling shared by
   `Session` and `RecordBaseline`, and the `angle` helper in `abductionCounter.js` that repeats `pose.js`'s.
6. **Shared UI and copy.** 7.1, 3.5, 5.1, then 6.1, 6.2, 6.3. The safety wording (6.1) must be in
   place before 3.6 rewrites `Session`. Done 2026-11-30. `<StatusText>` from 7.1's table wasn't needed: the
   status lines differ screen to screen, and `<ErrorText>` covers the repeated one.
7. **Big files.** 3.7, 7.2, then 3.6. Done 2026-11-30.
   - `Session`'s flow is a reducer (`lib/session/sessionFlow.js`, tested without rendering). `Join`'s step lives
     in the address (?step=) so Back works, so a reducer would be a second source of truth; its rules (which
     step, checks, where errors go) are pure functions in `lib/joinFlow.js` instead, also tested.
   - `useAction` is used where a form has one action and one server error (Team's invite, patient detail's
     notes, year of birth, baselines, joining the care team). The account sections keep their own state: one
     message there covers both "you typed nothing" and "the server said no", with focus moved to the field.
   - The follow-ups from phase 5: `useCamera` already turns the camera off when a page closes, so
     `RecordBaseline`'s own cleanup was removed; `pose.js` exports `vectorAngle`, used by the counters.
8. **Routing and performance.** 3.10, 4.1 (update the 1.3 check for multiple chunks), 2.8 (then 9.3),
   9.4. Done 2026-11-30:
   - The entry bundle went from 770 kB to 336 kB; `check:bundle` searches every chunk and fails above 400 kB.
   - A session loads MediaPipe from `/mediapipe/` and contacts no other site (checked in Chrome).
   - The CSP ships report-only. Checked in Chrome with it enforced (patient pages and a camera session): no
     violations. Enforce it after a release with no reports (see `infra/DEPLOYMENT.md`).
   - 9.4: `?debugFall=1` now shows pose detection time per frame (average and slowest 5%, GPU or CPU). The
     measurement on an older tablet still needs doing, with someone who has one.
9. **The rest.** 8.1 helper, 8.2, 9.8, 9.10, 9.13, 9.15, 9.16, 9.17, and finally 7.6 + 9.11 (docs). Done
   2026-11-30, except the Prettier formatting pass (9.6), which goes in a commit of its own.
   - 9.10, decided: the minimum is what Tailwind CSS v4 needs (Safari 16.4, Chrome 111, Firefox 114), so iPads
     on iPadOS 16.4 or later. Older iPads can't show the styles whatever the build does. Set as `build.target`.

---

## 1. Tooling gaps

- [x] **1.1 Add ESLint.** Six `eslint-disable` comments refer to rules that never run (e.g.
  `src/pages/Session.jsx:358`, `src/pages/Settings.jsx:221`), and `package.json` has no ESLint or
  Prettier. Add `eslint` + `eslint-plugin-react-hooks`, a `lint` script, and a CI step. The hooks rule
  will flag real problems, e.g. the effect at `src/pages/Session.jsx:93-115` uses `camera` without
  listing it as a dependency.
- [x] **1.2 Run the skipped test file.** `vitest.config.js` only includes `test/**/*.test.jsx`, so
  `test/cameraSetupWording.test.js` never runs, locally or in CI. It passes (5 tests) when included.
  Fix: change the pattern to `test/**/*.test.{js,jsx}`.
- [x] **1.3 Make the production build check reliable.** The `frontend-build` job in
  `.github/workflows/release-check.yml` already builds with `VITE_USE_MOCKS=false` in the merge queue,
  but its check (lines 65-67) has two weak points:
  - It searches only `dist/assets/index-*.js`. After code splitting (4.1), mock code or a dev token in
    another chunk passes unnoticed. Search `dist/assets/*.js`.
  - It looks for the text ``VITE_USE_MOCKS:`false` ``, which only exists because some code reads the
    whole `import.meta.env` object. After `config.js` (3.9) it may disappear and fail a correct build.
    Check for absence instead: no `DEMO2026`, no `movemint.mock.`, no `VITE_DEV_TOKEN`, no
    `VITE_DEV_ID_TOKEN` (9.2), no `debugFall` (9.9).

  The `tests.yml` frontend job runs only `npm ci` and `npm test`; add the lint step from 1.1 there.

## 2. Small correctness issues

- [x] **2.1 The wrong patient's data can show up.** `PatientDetail.jsx:23-29`, `PlanEditor.jsx:79`
  and `ExerciseTrends.jsx:17` load on `patientId` change but don't ignore a response that arrives late.
  Switching patients quickly can show the earlier patient. Fixed for free by `useLoad` (3.3).
- [x] **2.2 A sign-in error has no message.** `src/auth/providers.js:59` throws `fail("session_expired")`,
  but `MESSAGES` has no `session_expired`, so the message is `undefined`.
- [x] **2.3 A 401 at startup signs out twice.** The 401 handler in `request()` signs out, then the
  `catch` in `check()` (`src/auth/AuthContext.jsx:71-74`) signs out again and replaces the notice
  ("You are signed out" can become no notice).
- [x] **2.4 Cancelled requests look like network failures.** `request()` and `getSpeechAudio` turn
  every `fetch` failure into `ApiError(0, "network")`, including an `AbortSignal` cancel. Re-throw when
  `error.name === "AbortError"`.
- [x] **2.5 Timer leak in `sessionLinks`** (`src/pages/Session.jsx`). The upload-timeout timers are
  never cleared once the upload finishes.
- [x] **2.6 No error boundary.** A crash in `Session` (MediaPipe, camera) blanks the whole app. Add an
  error boundary around the routes that shows a calm "Something went wrong" page with a way back to
  Today and the safety text from 6.1.
- [x] **2.7 Sign-out leaves the previous person's settings on the device.** Tokens are in sessionStorage
  because shared devices are common (`src/auth/tokens.js:1-2`), but sign-out only calls `clearTokens()`.
  `movemint.planChangeSeen` (`Today.jsx:285`), `movemint.clinicianFirstRun` (`ClinicianInvite.jsx:17`),
  `movemint.tip.screenSettings` and `movemint.sound` stay in localStorage and aren't tied to a user, so
  the next person inherits them (e.g. a plan-change notice hidden for the wrong patient). Key per-user
  values by user ID, or clear them in `signedOut()` (`src/auth/AuthContext.jsx:44`). Easier after 3.8.

  Sign-out should also clear the spoken-audio cache in `src/lib/speech.js:40-58`. Every fetched clip is
  kept as an object URL for the page's lifetime and never released, so it grows during a long session if
  spoken lines include changing content (rep counts, names), and the next person on the device reuses the
  previous person's clips. Limit it to the most recent clips, call `URL.revokeObjectURL` on the ones
  dropped, and clear it on sign-out.
- [x] **2.8 MediaPipe is loaded from third-party servers at runtime.** `src/lib/pose.js:6-8` fetches the
  WASM from cdn.jsdelivr.net and the model from storage.googleapis.com when a session starts. Every
  patient session contacts two outside services (privacy, CSP), sessions can't start if a CDN is
  blocked, and `TASKS_VISION_VERSION` is a hand-copied string ("keep in sync with package.json"). Serve
  the WASM and model from `public/` (or bundle them) and take the version from the package.

## 3. Structural refactors

- [x] **3.1 Split `src/api/index.js` (1,431 lines) into real and mock.** Every function is
  `if (!USE_MOCKS) return request(...)` then 5–40 lines of mock code. Proposal: `api/http.js` (real) and
  a mock implementation with the same exports, `index.js` picks one. Put the mock implementation in
  the existing `src/mocks/` folder (e.g. `mocks/api.js`) next to the fake data it already holds
  (`accounts.js`, `clinic.js`, `today.js`…), so all mock code lives in one place. Benefits:
  - the real API surface fits on one screen;
  - mock code is fully left out of production (a `VITE_USE_MOCKS=false` build still contains
    `DEMO2026` and the `movemint.mock.*` keys);
  - the sessionStorage read/write-with-try/catch helper, copied about 8 times (`readStore`,
    `readClinic`, `readMockContact`, `readMockAlertEmail`…), becomes one `mockStorage(key, fallback)`.
- [x] **3.2 One low-level fetch helper.** `streamCoaching` and `getSpeechAudio` repeat the token header,
  error parsing and 401 handling from `request()`. Add a `rawRequest()` that returns the `Response`, and
  build `request()`, streaming and blob downloads on it.
- [x] **3.3 `useLoad(fn, deps)` hook.** About 12 screens (Today, Progress, MyHistory, PlanEditor,
  ExerciseTrends, PatientDetail…) repeat `useState({ status: "loading", data })` plus a `load` callback.
  Return `{ status, data, reload, setData }` and ignore stale responses (fixes 2.1).

  How it landed: `api/http.js` (real), `mocks/api.js` (mock), `api/core.js` (ApiError, the sign-out signal),
  and `api/index.js` choosing one. Two things keep mock code out of a production build, and both are needed:
  `api/index.js` reads `import.meta.env.VITE_USE_MOCKS` itself (a literal before bundling, so the choice is
  made before tree-shaking), and `vite.config.js` marks `src/mocks/` as side-effect free (otherwise its
  top-level fake data stays). `test/apiParity.test.js` checks both sides export the same calls.
- [x] **3.4 `useAction(asyncFn)` hook.** `PatientDetail` has 9 `busy`/`saving`/`error` state pairs,
  `AccountSettings` 7, `Team` 5. Return `{ run, busy, error }`.
- [x] **3.5 One shared `<Dialog>`.** The focus trap is copied in `IdleTimeout.jsx:91`,
  `SignOutConfirm.jsx:30` and `SessionHelp.jsx:193`; TapToCount and EmergencyContact have dialogs too.
  Use one component (or the native `<dialog>` with `showModal()`) so keyboard and screen-reader
  behaviour stays consistent.
- [x] **3.6 `Session` page flow as a reducer.** `src/pages/Session.jsx` has a `step` string plus about
  10 pieces of state and refs, changed from many callbacks. A `useReducer` with named actions
  (`SAFETY_PASSED`, `PART_FINISHED`, `FALL_DETECTED`…) keeps the flow in one place and testable without
  rendering. Smaller cleanups there:
  - `notifyFallContact && Boolean(fallContactBy)` appears 3 times;
  - the `reportFall(...).then(...).catch(...)` chain is written twice;
  - `unwellAnswer` holds both the fall answer and the unwell answer.

  `pages/Join.jsx` has the same problem: the `Join` component alone is about 320 lines (lines 47–368)
  of steps and state, so splitting the file (7.2) won't be enough. Use the same reducer approach there.
- [x] **3.7 Split `src/pages/clinician/PatientDetail.jsx` (1,039 lines, 18 components).** Move `Notes`,
  `UnwellReports`, `Baselines`, `BirthYear` and `ResultRow`/`SessionSummary` to
  `src/components/clinician/`, like `CareTeam` and `ExerciseTrends` already are. While moving them,
  replace `key={index}` on lists that reload (`PatientDetail.jsx:600` and `:879`) with a stable ID.
- [x] **3.8 One browser-storage module.** Outside the mocks (3.1), about 20 `*_KEY` constants (`TZ_KEY`,
  `SOUND_KEY`, `TIP_KEY`, `SEEN_KEY`, `FIRST_RUN_KEY`, `BIRTH_YEAR_KEY`…) each wrap
  `localStorage`/`sessionStorage` in their own try/catch, in 9 files (`tokens.js`, `providers.js`,
  `invite.js`, `display.js`, `speech.js`, `CameraSetup.jsx`, `Today.jsx`, `ClinicianInvite.jsx`,
  `mocks/accountStore.js`). Add `src/lib/storage.js` with safe get/set and one list of every key, so it's
  clear in one place what the app keeps on the device (privacy, and what sign-out must clear).
- [x] **3.9 One `src/config.js` for environment flags.** `VITE_USE_MOCKS` is read in three places with
  two different checks: `src/api/index.js`, `src/auth/providers.js:24` (`!== "false"`) and inside a
  component at `src/components/session/LiveSession.jsx:43` (`=== "false"`). Read it once and export
  `USE_MOCKS`, `IDLE_MINUTES` (from `IdleTimeout.jsx`) and the Cognito settings.
- [x] **3.10 Route table in `App.jsx`.** Access is decided by inline `only()`, `patientOnly()` and
  `clinicianOnly()` calls, plus special cases for `/join` and `/clinician/team`. A small table
  (`{ path, element, access }`) puts every access rule in one reviewable list, and pairs well with the
  `React.lazy` work in 4.1. Give each entry a `title` too, and set `document.title` on navigation (e.g.
  "Today · MoveMint"). Today every screen is just "MoveMint" (`index.html:8`), so screen-reader users and
  people with several tabs open can't tell pages apart (WCAG 2.4.2, Page Titled).

## 4. Performance

- [x] **4.1 Code-split by route.** Everything ships in one 750 KB chunk, so patients download the
  clinician pages and vice versa. `React.lazy` on the `clinician/*` pages and on `Session` (MediaPipe)
  in `src/App.jsx`.

## 5. Minor consistency points

- [x] **5.1 Text size tokens.** About 18 hard-coded sizes like `text-[2rem]` in clinician pages, where
  the patient side uses tokens (`text-display`, `text-lead`). Add e.g. a `text-title` token.

  The same applies to colours: `src/components/session/CameraView.jsx:9-11` copies `--color-ink`,
  `--color-ground` and `--color-mint` as hex values. The high-contrast theme in `index.css` uses different
  values, so the body outline on the camera screen ignores the person's contrast setting, and the copies
  go stale if the palette changes. Read them with
  `getComputedStyle(document.documentElement).getPropertyValue("--color-ink")` when drawing starts.
- [x] **5.2 Use `patientPath()` everywhere.** It exists in the API module, but about 10 calls still build
  `/api/patients/${encodeURIComponent(id)}` inline.
- [x] **5.3 Light type checking.** JSDoc already describes most data shapes. `// @ts-check` or a
  `jsconfig.json` with `checkJs` would catch shape mismatches cheaply. A full TypeScript migration is
  optional.

## 6. UI text (copy)

Decision, 2026-11-30: the app isn't being translated, so no i18n library and no single file for all
strings. Text used on only one screen (headings, body text, button labels) stays in the JSX next to
its markup, where it's easiest to read and review. Only text that must stay the same across screens
moves into shared modules. That extends what already exists: `src/lib/spokenLines.js` (spoken lines),
`src/lib/onScreen.js` (short camera messages), and `NOTICES` / `MESSAGES` / `CODE_ERRORS`
(sign-in and API errors).


  How it landed: `jsconfig.json` plus `// @ts-check` per file, checked in CI (`npm run typecheck`). Turning
  `checkJs` on everywhere gave 476 errors, nearly all from incomplete JSDoc rather than bugs, so files opt in
  as they're clean: `lib/`, `auth/tokens.js`, `hooks/`, `config.js`, `routes`' helpers. Add `// @ts-check` to
  a file when you next work on it.
- [x] **6.1 One source for safety and emergency wording.** This matters most. "Call 911" text appears
  16 times across 7 files with slightly different phrasing: `SessionHelp.jsx` has its own `CALL_911`
  list, `Help.jsx` and `Unwell.jsx` each have their own "Call 911 now if you have:", and `Session.jsx`
  (`FallReport`) writes the fall message twice. Also in `FallCheckIn.jsx`, `ClinicianHelp.jsx` and
  `PatientDetail.jsx`. Move it all to `src/copy/safety.js` (the 911 symptom list, the unwell advice, the
  fall message, "MoveMint does not call emergency services"), so a wording change is one reviewed edit.
  Keep the spoken version (`UNWELL_LINE`, "9 1 1") next to the written one, so they're changed together.
- [x] **6.2 Shared generic messages.** "We couldn't reach MoveMint…" appears 8 times, and "Back to Today"
  8 times. Put repeated phrases in `src/copy/common.js`. Leave one-screen text in place.
- [x] **6.3 Tests import the copy.** Tests that check safety text should import the constants from
  `src/copy/` instead of repeating the sentence, so a wording change doesn't break tests for no reason.
  Keep at least one test that asserts the exact 911 sentence, so a change to it is always deliberate.

## 7. Component structure

The overall layout is fine and stays: `pages/` for routes, `components/` grouped by feature
(`session/`, `clinician/`), helpers in `lib/`. The fixes below are targeted, not a reorganization.

Rule of thumb for splitting: move a sub-component into its own file when it has its own state, runs
past about 80 lines, or is used in more than one place. Small display-only helpers used by one file
stay in that file.

Order: the moves (7.3, 7.5) first, as one PR with no logic changes, so the new building blocks in
7.1 are created in `components/ui/` and not moved a second time. Then 7.1, then 7.2. 7.4 can go any
time after the moves.

- [x] **7.1 Shared building blocks in `src/components/ui/`.** The same Tailwind class strings are
  copied between files. With Tailwind, make a small component, not a shared class constant. Shared
  building blocks also keep the design rules for older adults (readable sizes, tap targets) in one place.

  | New component | Replaces |
  |---|---|
  | `<Card>` | `CARD`, identical in `Team.jsx` and `PatientDetail.jsx`, and the same card classes in 5 places |
  | `<PageTitle>` | the same patient-page `<h1>` classes about 18 times, and `text-[2rem]` on clinician pages about 9 times (see 5.1) |
  | `<ErrorText>` / `<StatusText>` | `role="alert"` paragraphs with ad hoc classes, in about 25 places |
  | `<Input>` (compact) | `INPUT` in `Invites.jsx` and `PlanEditor.jsx`, and Team's field styles. `TextField` only covers the large patient-side field, so about 26 `<input>`s are styled by hand |
  | `<Th>` / `<Td>` | `TH`/`TD` repeated in `Team.jsx` and `PatientDetail.jsx` |
  | `<BigNumber>` | `BIG_NUMBER`, copied in `TapToCount.jsx` and `RestBetweenSets.jsx` |
  | `<Dialog>` | see 3.5 |

- [x] **7.2 Split files with too many components.** Using the rule of thumb above:

  | File | Lines | Components |
  |---|---|---|
  | `pages/clinician/PatientDetail.jsx` | 1,039 | 18 (see 3.7) |
  | `pages/Join.jsx` | 617 | 3, but `Join` itself is about 320 lines (see 3.6) |
  | `pages/Today.jsx` | 338 | 9 |
  | `pages/clinician/PatientList.jsx` | 508 | 8 |
  | `pages/ClinicianInvite.jsx` | 366 | 8 |
  | `pages/Settings.jsx` | 492 | 7 |
  | `components/session/CameraSetup.jsx` | 481 | 7 |
  | `components/AccountSettings.jsx` | 482 | 4 |
  | `components/session/TapToCount.jsx` | 435 | 5 |

- [x] **7.3 Move files to the right folder.**
  - `pages/` holds routes only. `pages/clinician/AccessHistory.jsx` and `pages/clinician/Programme.jsx`
    are sections inside `PatientDetail`, and `pages/clinician/ClinicianHelp.jsx` is a section inside
    `Help`. Move them to `components/clinician/`.
  - The top of `components/` mixes building blocks with Settings sections. Building blocks (Button,
    TextField, Heading, Icons, Logo) go to `components/ui/`. AccountSettings, DisplaySettings,
    ReminderSettings, EmergencyContactSection and SignOutConfirm go to `components/settings/`.
  - `lib/useCamera.js` is a hook, so it goes to `hooks/`. It's used by both `pages/Session.jsx` and
    `pages/clinician/RecordBaseline.jsx`. Check whether the camera start/stop and error handling around it
    is duplicated between the two, and move any shared part into the hook.
  - Files the target layout must also place: `AppShell` and `StepLayout` (layouts, to `components/ui/`
    or `components/layout/`), `Pictogram` and `RouteLine` (patient-side, used by Today, Progress and
    the session bar), `src/auth/` (stays; `IdleTimeout` uses `<Dialog>` from 3.5), `src/data/exercises.js`
    (stays), and `lib/prescription.js` / `lib/display.js`.
  - **Before the move PR, add an `@/` import alias** (`vite.config.js`, `vitest.config.js` and the
    `jsconfig.json` from 5.3) and switch imports to it. Tests import `src/lib/...` directly about 30
    times, and `vi.mock("../src/lib/useCamera.js")` (3 files), `speech.js` and `pose.js` mock by path.
    A stale `vi.mock` path doesn't fail: the mock just stops applying, and the real camera or
    MediaPipe module loads. After the move, check that every `vi.mock` path still exists.
- [x] **7.4 Date and number formatting in `src/lib/format.js`.** `components/clinician/common.jsx` mixes
  components with plain functions. Move `formatDate`, `formatDateTime`, `formatDay`, `ago` and `percent`
  out, and use them in `Today.jsx`, `Progress.jsx` and `MyHistory.jsx`, which each format dates their
  own way. `Flags`, `LoadState` and `SmallButton` stay in `common.jsx`.
- [x] **7.5 Group `lib/` by area.** `lib/` has 23 files in one folder covering unrelated things. Suggested
  subfolders:
  - `lib/pose/`: `pose.js`, `framing.js`, `standingCalibration.js`, `fallDetection.js`, `handStop.js`,
    `bodyOutline.js`, and `counters/`
  - `lib/session/`: `liveSession.js`, `liveCoaching.js`, `coachingTransport.js`, `feedbackStream.js`,
    `pendingUploads.js`
  - `lib/speech/`: `speech.js`, `voiceAnswer.js`, `spokenLines.js`
  - the rest (`invite.js`, `contactChannel.js`, `helpBack.js`…) stays at the top of `lib/`.

  `abductionCounter.js` is only the shared base for `counters/shoulder_abduction.js` and
  `counters/side_leg_raise.js`, so move it into `lib/counters/` (as a shared file, not one the
  `import.meta.glob` there picks up as a counter). Its `angle` helper repeats `angle` in `pose.js`.
  The glob in `counters/index.js` loads every `./*.js` except `index.js` and throws when a file's `id`
  doesn't match its name, so a plain `counters/abductionCounter.js` crashes the app at load. Put it in
  `counters/shared/`, or change the filter.

  Paths outside `frontend/src` that this move breaks:
  - `backend/tests/test_exercises.py:19` hard-codes `frontend/src/lib/counters` (backend tests fail).
    Move it in the same PR.
  - `frontend/scripts/fall-replay.js:23` imports `../src/lib/fallDetection.js` (`npm run fall:replay`).

Target layout:

```text
src/
  pages/               routes only
    clinician/
  components/
    ui/                Button, TextField, Input, Card, Dialog, PageTitle, ErrorText, BigNumber, Heading, Icons, Logo,
                       Pictogram, RouteLine
    layout/            AppShell, StepLayout, ErrorBoundary
    settings/          AccountSettings, DisplaySettings, ReminderSettings, EmergencyContactSection, SignOutConfirm
    session/           (as now)
    clinician/
      patient-detail/  Notes, UnwellReports, Baselines, BirthYear, ResultRow, AccessHistory, Programme
      ...              CareTeam, ExerciseTrends, Invites, ClinicianHelp
  copy/                safety.js, common.js (section 6)
  hooks/               useLoad, useAction (3.3, 3.4), useCamera (from lib/)
  lib/                 format.js, storage.js, plus the existing logic grouped by area (7.5)
    pose/              pose, framing, calibration, fall detection, counters/
    session/           live session, coaching, uploads
    speech/            speech, voice answers, spoken lines
  mocks/               fake data and the mock API (3.1)
  config.js            environment flags (3.9)
```

- [x] **7.6 Update the docs last.** `frontend/README.md` points at `src/api/index.js` ("All data goes
  through `src/api/index.js`") and at `lib/...` paths that 3.1 and 7.5 change. Update it once the moves
  land. Other files that name `frontend/src/...` paths (comments and docs, so nothing fails if they go
  stale): `backend/app/{exercises,models,patient_api,seed,speech}.py`, `backend/README.md`,
  `infra/modules/app/auth.tf` and `docs/email-only-alerts.md`. Find them with
  `git grep -n "frontend/src/" -- ':!frontend'`. (`AGENTS.md` has no frontend paths.)

## 8. Tests

- [x] **8.1 Shared render helper.** 23 test files set up `MemoryRouter`, auth and mocks themselves; only
  `framing.test.jsx` has a helper. Add `renderWithApp({ route, user })` in `test/` so tests are shorter
  and stay in step when providers change. Good to do alongside 7.3, which touches many imports anyway.

  Also reset localStorage between tests. `test/setup.js` clears sessionStorage after each test but not
  localStorage, so five test files clear it by hand (`live`, `round2`, `a11y`…) and
  `today-extras.test.jsx:17` removes one key. A value written by one test (sound, display settings) can
  leak into the next, so results can depend on test order. Add `localStorage.clear()` to the shared
  `afterEach` and remove the manual copies.
- [x] **8.2 Name test files after features.** `round2.test.jsx` is named after a milestone and covers six
  unrelated features (access history, daily reminder, trends, programme, your information, display
  settings). Move each into the matching feature's test file. The split between `live.test.jsx` and
  `liveSession.test.jsx` isn't clear from the names either.
- [x] **8.3 Unit tests for untested `lib/` modules.** No test names `contactChannel.js`, `helpBack.js`,
  `onScreen.js` or `abductionCounter.js`. Some may be covered through screen tests (`abduction.test.jsx`
  likely covers the counter). `contactChannel.js` matters most, because it decides how a fall alert
  reaches the family contact. Give it its own small test.

## 9. Notes and additions

<!-- Add new findings, decisions and who's taking what here. -->

- **Open decision: React 19.** React is on 18.3.1. Decide whether upgrading is part of this refactor or
  explicitly deferred, so it doesn't get mixed into unrelated changes.
- **Decided, 2026-11-30: write `useLoad` / `useAction` ourselves** (`src/hooks/`). TanStack Query's defaults
  (retrying 401s, refetching on tab focus, a cache that outlives sign-out) would all need changing here, and
  nothing needs shared caching yet. Screens call `useLoad`, so it can be swapped in later if that changes.
  The notes that led to it:
- **(Was) open decision: write `useLoad` / `useAction` (3.3, 3.4) ourselves or use a library.** TanStack Query
  already ignores and cancels stale requests, retries, caches, and reloads data after a save
  (`invalidateQueries`), which is what `PatientDetail`'s 9 busy/error pairs do by hand. React Router v7
  loaders/actions are the other option, but the app uses declarative `<BrowserRouter>`
  (`src/main.jsx`), so that also means a router migration. Writing our own is fine for this project;
  record the choice here. If we write our own, `useLoad` should cancel the old request with an
  `AbortSignal`, not only ignore its result.

Additions from a second review, 2026-11-30:

- [x] **9.1 Pass `AbortSignal` through the API.** `AbortController` is used in one place only
  (`src/lib/liveCoaching.js:26`), so 2.4 has almost nothing to act on. Let API functions take a
  `signal` and pass it to `fetch`; `useLoad` (3.3) aborts the previous request when its deps change.
- [x] **9.2 Keep dev-only code out of production builds.** Every `VITE_*` variable is baked into the
  bundle as plain text. `VITE_DEV_TOKEN` (`src/auth/providers.js:380`), `VITE_DEV_ID_TOKEN` (`:316`)
  and `devProvider` should be left out of production builds like the mocks in 3.1, and the build check
  in 1.3 should assert they're absent. Today's release check covers only `VITE_DEV_TOKEN`.
- [x] **9.3 Add a CSP and Permissions-Policy in CloudFront.** Tokens are in sessionStorage, so any XSS can
  read them, and a Content-Security-Policy is the main defence. `infra/modules/app/web.tf` already uses
  AWS's managed SecurityHeadersPolicy (HSTS, `nosniff`, frame options, `Referrer-Policy`), but that has
  no CSP or Permissions-Policy. Replace it with a custom response headers policy that keeps those and
  adds a CSP with `script-src 'self' 'wasm-unsafe-eval'` (MediaPipe's WASM needs it) and
  `Permissions-Policy: camera=(self), microphone=(self)`. Do it after 2.8, since then no outside origins
  are needed. It's an infra change, so it goes out with an infra release, and a wrong CSP blanks the
  app: check it on dev first, or ship it as `Content-Security-Policy-Report-Only` first.
- [ ] **9.4 Measure pose detection on a low-end device.** `detectForVideo` runs synchronously on the main
  thread in every video-frame callback (`src/lib/useCamera.js:128-147`). Older adults often have older
  tablets and laptops, where this can make buttons, speech and the fall-alert UI lag. Measure frame time
  first. Moving inference into a Web Worker is the standard fix; probably a separate piece of work.
- **9.5 End-to-end tests: not planned** (decision, 2026-11-30). The refactor relies on the jsdom tests,
  lint, type checks and the coverage floor instead.
- [x] **9.6 Add Prettier with ESLint (1.1).** 1.1 notes Prettier is missing but only adds ESLint. Do the
  formatting pass as one commit and list it in `.git-blame-ignore-revs`.
- [ ] **9.7 Error boundary reports the error (2.6).** A crash on a patient's device is otherwise invisible
  to us. Send it to the backend, or at least log it in a structured way.
  Done so far: `ErrorBoundary.jsx` logs one structured `movemint.crash` line. Still to do: a backend
  endpoint to send it to.
- [x] **9.8 Pin dependency versions consistently.** `react-router-dom` uses `^7.18.5` while React and
  MediaPipe are pinned exactly.
- [x] **9.9 Debug switches ship to production.** `?debugFall=1` turns on the fall-detector overlay and
  console logging in production builds (`src/components/session/FallDebug.jsx:11-17`), and `?state=` is
  read in `src/api/index.js:119` (goes away with 3.1). Put them behind `import.meta.env.DEV` (or
  `config.js`, 3.9) so the code is left out of the production build. Fits with 9.2.
- [x] **9.10 Decide which browsers we support.** `vite.config.js` sets no `build.target`, and Vite's
  default only covers fairly recent browsers. Older adults are more likely to be on an old iPad stuck on an
  older iOS. Pick a minimum (e.g. Safari 15), set `build.target`, and test the camera screen there once
  (older Safari has gaps in WASM and video-frame support).
- [x] **9.11 Split up `frontend/README.md` (564 lines).** It mixes how to run the app with how features
  behave (the fall check-in alone is about 100 lines, plus sign-in, prescriptions, privacy screens). Keep
  setup, mock vs. backend, tests and structure in the README; move behaviour sections to
  `docs/frontend/*.md`. Do it in the same pass as 7.6.
- [x] **9.12 Coverage for the safety-critical logic.** Vitest has no coverage set up. Add
  `@vitest/coverage-v8` with a minimum threshold on `lib/fallDetection.js`, `lib/contactChannel.js` and
  the counters, so the restructuring (7.5) can't quietly lose their tests. Builds on 8.3.
- [x] **9.13 Automated dependency updates.** `.github/` has workflows but no Dependabot config. Add one
  for `frontend/` (grouped minor/patch updates) and `npm audit --audit-level=high` in CI.
- [x] **9.14 Check bundle size before and after.** 4.1 states the 750 KB figure but nothing measures it
  again. Add `rollup-plugin-visualizer` (or `vite-bundle-visualizer`) to see what's in the chunk.
  Optionally fail CI if the patient entry chunk grows past a set size.
- [x] **9.15 Serve the font as `.woff2`.** `src/index.css:5` loads a `.woff`; `.woff2` is about 20–30%
  smaller. Preloading it in `index.html` also avoids the text visibly switching fonts on first load.
- [x] **9.16 Web app manifest.** `index.html` has a `theme-color` but no manifest. With one, patients can
  "Add to Home Screen" and get an app icon, which is easier than finding a bookmark. Offline support (a
  service worker) isn't needed.
- [x] **9.17 `<noscript>` message in `index.html`.** With JavaScript off, the page is blank.

Deployment:

The frontend is deployed. `infra/modules/app/web.tf` serves `frontend/dist` from a private S3 bucket
through CloudFront, with a CloudFront Function that sends paths without a file extension to
`index.html`. Release step B in `infra/DEPLOYMENT.md` builds the app, syncs assets first (no `--delete`,
so old chunks stay for open tabs), uploads `index.html` last with `no-cache`, and invalidates the cache.
The merge queue builds the frontend in `release-check.yml` (see 1.3). So this refactor can break
production, and these matter:

- [x] **9.18 Keep the session upload format unchanged.** The uploaded session JSON is a contract with
  `data_pipeline.frontend`, which lands and processes it in the deployed workflow. 3.1 and 7.5 move the
  code that builds and sends it. If its shape changes by accident, uploads still succeed but the pipeline
  rejects or misreads them later. Keep the payload identical, and add a test that checks the app's upload
  against the pipeline's expected schema (`data_pipeline/tests/frontend_fixtures.py` has sample sessions).
- **What the current hosting already handles, and what to check:**
  - Already handled: `index.html` is uploaded with `no-cache`, and old chunks stay in the bucket, so a
    tab left open across a deploy still loads. The error boundary (2.6) should still catch a failed
    chunk load and offer a reload.
  - Already handled: unknown paths return `index.html`, so `/clinician/patients/123` works on reload.
    Don't add a route whose last path segment contains a `.`, because the CloudFront Function treats
    that as a file.
  - To check with 2.8: self-hosted MediaPipe adds several MB. Confirm `aws s3 sync` uploads `.wasm` as
    `application/wasm` (look at the object's metadata after the first deploy), or loading falls back
    to a slower path or fails.
  - To do with 4.1: update the release check from 1.3 so it searches every chunk.
  - The security headers in 9.3 are an infra change to `web.tf`, not a frontend change.

Considered and not planned: Storybook for `components/ui/` (too much for about 8 building blocks), a full
TypeScript migration (5.3's `checkJs` gives most of the benefit), and a state management library (three
small contexts don't need one).

Process notes:

- **Keep file moves and logic changes in separate PRs.** Section 7 touches almost every import. Do the
  moves (7.3, 7.5) as one PR with no logic changes, land it quickly and tell the team, since it will
  conflict with every open branch. Mixing moves and edits makes review and `git blame` hard.
- **Turn on type checking (5.3) before the moves, not after.** `checkJs` catches broken imports and
  shape mismatches across the reorganization, so it's most useful while files are moving.
- **Let callers override classes on shared components (7.1).** Callers will pass extra `className`s, and
  conflicting Tailwind classes don't override predictably. Use `clsx` + `tailwind-merge`, or a fixed
  `variant` prop, from the start.
