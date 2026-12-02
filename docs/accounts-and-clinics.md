# Sign-in, clinics and care teams

The design rules for who can sign in and who can see which patient. Endpoints and error codes are in
[backend/README.md](../backend/README.md); the Cognito resources are in
[infra/modules/app/auth.tf](../infra/modules/app/auth.tf); the screens are in
[frontend/sign-in.md](frontend/sign-in.md).

## Sign-in: email codes, no passwords

| Decision | Why |
| --- | --- |
| Everyone signs in with a code emailed by Cognito (`EMAIL_OTP`, Essentials plan, `ALLOW_USER_AUTH` only) | Older adults forget passwords; an email code needs nothing to remember and no reset flow |
| MFA off | The email code is the only factor the app handles; a second factor would ask for something the screens can't take |
| Public app client, no secret; `prevent_user_existence_errors` on | A single-page app can't keep a secret; the sign-in form can't be used to find out who has an account |
| Access and ID tokens 60 minutes, refresh 30 days; tokens in `sessionStorage`; idle sign-out after 15 minutes | Short-lived tokens, nothing left behind on a shared computer |
| Roles (patient, clinician, clinic head) come from the app database, not Cognito groups | One source of truth, checked on every request; a Cognito account alone gets no access |
| Codes are sent through SES by a custom sender Lambda; a pre sign-up Lambda allows only listed inboxes | Branded emails; the demo stays invite-only until SES production access ([DEPLOYMENT.md](../infra/DEPLOYMENT.md#who-is-in-the-app)) |
| `AUTH_MODE=dev` swaps Cognito for a local signing key checked by the same code; the default is `cognito` | Local development and e2e tests need no AWS, and a deploy can't accept dev tokens by accident |

## Setting up a clinic

1. MoveMint runs `create-clinic` (`python -m backend.app.admin`, or `backend.app.migrate` on the demo
   host). It creates the clinic and emails an invite to its first head.
2. The head opens the emailed link (`APP_URL/clinician-invite`) and signs up like anyone else. No
   Cognito console step.
3. Heads invite the clinic's other clinicians from the app.
4. A clinic left without a head who can sign in gets a new one with `invite-head`.

## Clinic structure and access

1. A clinician belongs to one clinic. A clinic has at least one head; a head is a clinician with extra
   permissions and can treat patients too.
2. Clinicians see only patients on their care team. Heads see every patient in their clinic, and add
   themselves to a care team before changing anything, so the record shows who was involved.
3. A clinician in another clinic gets 404, not 403, so they can't tell whether a patient exists.
4. A clinician removed from their clinic keeps their sign-in but gets no access.

| Action | Full | View only | Head, not on the care team |
| --- | --- | --- | --- |
| See progress, history, notes | ✓ | ✓ | ✓ |
| Write notes | ✓ | ✓ | ✗ |
| Change the plan, approve baselines, pause or discharge | ✓ | ✗ | ✗ |
| Acknowledge "I feel unwell" | ✓ | ✗ | ✗ |
| Change the care team | heads only | heads only | ✓ |

Notes can't be edited or deleted and show who wrote them. Acknowledging clears the patient's flag, so
only someone with full access can.

## Alerts

"I feel unwell" and possible-fall emails go to the patient's main clinician (each patient has exactly
one, always with full access). The emergency contact is emailed too when the patient saved their email
and agreed: once in Settings for "I feel unwell", and per session on the safety screen for falls.
A retried alert goes to whoever is main clinician at the time of the retry. Alerts are email only
(`NOTIFY_SMS=off`); turning texts on later needs only settings and an SNS route, no code change.

## Invites and referral codes

- Only heads invite clinicians. Invites last 7 days and can be resent.
- An invite is matched to the person's verified sign-in email (the `X-Id-Token` header); the emailed link
  carries no token.
- The patient-email check happens on accepting, because the database doesn't store patient emails. A
  sign-in that already belongs to a patient or clinician is refused ("Use your work email").
- Any clinician can create referral codes. Redeeming one puts the patient on the creator's care team,
  with the creator as main clinician.

## Removing a clinician

The head picks a new main clinician for each of their patients first. Removal cancels their unused codes
and pending invites. Their notes and approvals keep their name: the membership is marked removed, not
deleted. Patients see their care team by first name, and a care-team change shows in their history.

## Next steps

- Escalate an unwell report to the clinic's heads if the main clinician hasn't acknowledged it within a
  set time.
- Per-patient time zones beyond the browser's zone at sign-up (Settings already offers Canadian zones).
