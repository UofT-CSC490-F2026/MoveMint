# Sign-in

How this part of the web app behaves. Running it, the structure and the tests: [frontend/README.md](../../frontend/README.md).

Sign-up sends the browser's time zone, so "today" is the patient's own day (if the server doesn't know
that zone, sign-up goes ahead with Toronto). Settings shows the zone in plain words ("Eastern time
(Toronto, Ottawa)"), offers this computer's zone when it differs, and lets people pick a Canadian zone.

**There are no passwords.** Patients and clinicians sign in with a code sent to their email: 8 digits from Cognito at sign-in, 6 to confirm a new account or a changed email (the screens accept 6–8 at sign-in).

Signed out, people see Welcome → Sign in, or "I have a code" → one question per screen: code, first
name, year of birth, email, the 6-digit code from the email. Only the year of birth is asked
(age 18–120; a mistake is explained on that step), and clinicians see "About 78 (born 1948)" on the
patient page. Patients who joined before it was asked are invited on Today ("Add your year of birth",
below the plan) and add it in Settings, where anyone can also fix it. Clinicians can add or change it on
the patient page. Every change is audit-logged, so the patient sees who changed it. Then the referral code is redeemed
(`POST /api/patients`) and they land on Today. Someone with an account but no code yet (backend
`not_registered`) only gets the code, name and year steps. Help is open to everyone; signing out is in
Settings (and on Help for someone who hasn't entered their code yet).

After 15 minutes without use (`VITE_IDLE_MINUTES`) an "Are you still there?" dialog counts down 2 minutes,
then signs out. It never runs on `/session/...`, because people exercise away from the keyboard.

How sign-in works depends on the mode (`src/auth/providers.js`):

| Mode | When | Sign-in |
|---|---|---|
| mock | `VITE_USE_MOCKS` unset/true | Demo accounts: margaret@example.com, lee@example.com (clinician); code `DEMO2026`; `USED2026` and `OLD20260` show the errors; any 6 digits for every email code |
| dev | `VITE_USE_MOCKS=false` + `VITE_DEV_TOKEN` (+ optional `VITE_DEV_ID_TOKEN`) | One person at a time, set with `sh scripts/dev-as.sh <sub> [email]` (see "Run with the backend"; backend `AUTH_MODE=dev`); Sign in is one button, no email code. The ID token carries a verified email, for accepting a clinic invitation |
| cognito | `VITE_USE_MOCKS=false` + `VITE_COGNITO_REGION` + `VITE_COGNITO_CLIENT_ID` | The real user pool (not yet tried: the pool doesn't exist yet) |

Tokens are kept in sessionStorage (gone when the browser closes, never in the URL). Who the person is
always comes from `GET /api/me`.

**Signing in** (`pages/SignIn.jsx`): the email, then the code.
- Cognito `InitiateAuth` with `AuthFlow: "USER_AUTH"` and `PREFERRED_CHALLENGE: "EMAIL_OTP"` emails the
  code; `RespondToAuthChallenge` (`EMAIL_OTP`, `EMAIL_OTP_CODE`) checks it and returns the tokens.
- "Send a new code" starts again (a new session); "Use a different email" goes back.
- An email with no account isn't revealed: it goes to the code step, and the code doesn't match.
- A wrong code can be typed again. When the code stops working (the sign-in session ran out, or too
  many tries), it says to send a new one.
- Someone who made an account but never typed the joining code (`UserNotConfirmedException`) is sent a
  new joining code (`ResendConfirmationCode`) and carries on joining from the code step.
- Any other step Cognito asks for (MFA, a password) is refused in plain words; the pool shouldn't ask.

**Joining** (`pages/Join.jsx`): `SignUp` with no `Password`, then `ConfirmSignUp` with the emailed code.
`ConfirmSignUp` returns a session, and `InitiateAuth` (`USER_AUTH`) with that session signs them in without
a second code. Then the referral code is redeemed. If that sign-in fails (say the session ran out), the
screen says the account is ready and offers Sign in; signing in then asks only for the care team's code.

**Joining from an emailed invite** (`lib/invite.js`, `pages/Join.jsx`): the email's link is
`/join#invite=CODE`. The code is moved out of the address at once (so it isn't left in history on a shared
computer) into this tab's sessionStorage, and `POST /api/invites/lookup` says whether it can still be
used. If so, the code step is skipped and the first name is filled in: name, year of birth, email, the
code from the email, Today. If it ran out or was used, that's said straight away, with "Type a code
instead". Someone who already has an account signs in (Sign in comes back to `/join`) and gets one screen:
join this clinician's care team, with the year of birth only if it's missing. Redeeming sends the Cognito
ID token in `X-Id-Token`, so the API can check the invited email; a different email is told which address
the invite went to (masked). Mock invites: `JOIN2026` (for grace@example.com, a new patient) and
`BACK2026` (for margaret@example.com, who already has an account).

**For the cloud track** (see `docs/backend-handover.md`): passwordless sign-in needs the Essentials
feature plan, email sent through SES, `EMAIL_OTP` allowed as a first sign-in factor, MFA off, and an app
client with `ALLOW_USER_AUTH` and `ALLOW_REFRESH_TOKEN_AUTH`. Set the app client's sign-in session to
the longest allowed (15 minutes), so there's time to find the email.
