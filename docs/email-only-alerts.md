# Email-only alerts (Option B): steps for an agent

**Done (2026-11-29)** on `add-fall-detection`, fall alerts included. Left for the cloud track: the prod
settings in step 8 and SES production access.

Prod sends no SMS (AWS free-tier account). The clinician alert is already email; this change lets the
**emergency contact** be emailed instead of texted, and turns every SMS path off by a setting.

## Decided

- New nullable `patients.emergency_contact_email` (max 254). Phone stays, so the clinician can call.
- Rename consent `text_contact_when_unwell` → `notify_contact_when_unwell`; API field
  `textWhenUnwell` → `notifyWhenUnwell`. Frontend and backend ship together, so no alias.
- New setting `NOTIFY_SMS` (`on` / `off`, default `off`). Contact channel: email if the contact has an
  email; else SMS only when `NOTIFY_SMS=on` and the phone is textable; else `skipped` with a reason.
- Turning on consent needs a contact email while `NOTIFY_SMS=off` (422 `contact_email_needed`).
- Reminders: `channel: "sms"` is refused while SMS is off (422 `sms_disabled`); stored SMS reminders
  are skipped at send time, not deleted.
- `GET /api/me` adds `smsEnabled` so the frontend can hide SMS choices.
- Addresses in the audit log are masked with `accounts.mask_email`, as invites do.

## Steps

### 1. Branch

```sh
git switch main
git pull
git switch -c email-only-alerts
```

### 2. Migration `0022`

Create `backend/migrations/versions/0022_contact_email.py` (`revision = '0022'`, `down_revision = '0021'`,
same docstring style as `0021`):

- `upgrade`: `op.add_column('patients', sa.Column('emergency_contact_email', sa.String(254), nullable=True))`;
  `op.alter_column('patients', 'text_contact_when_unwell', new_column_name='notify_contact_when_unwell')`.
- `downgrade`: rename back, drop the column.

### 3. Backend

| File | Change |
|---|---|
| `backend/app/models.py` | Add `emergency_contact_email`; rename `text_contact_when_unwell` (line ~130). `ALERT_CHANNELS` already allows `email`. |
| `backend/app/config.py` | Add `notify_sms: bool = False`, read from `NOTIFY_SMS` (`on`/`off`, reject anything else like `NOTIFY_MODE`). |
| `backend/app/patient_api.py` | `EmergencyContactIn`: optional `email` (validate with `accounts.EMAIL`, 422 `invalid_email`), `notify_when_unwell` replaces `text_when_unwell`. `contact_view`: add `email`, rename the flag. PUT: enforce `contact_email_needed`; audit `contact.changed` with `notifyWhenUnwell` and masked `email`. DELETE: also clear the email. |
| `backend/app/notify.py` | `queue_unwell_alerts`: pick the channel per the rule above; email alerts to the contact get a subject (e.g. `MoveMint: <first name> reported feeling unwell`) and the `contact_message` body. Pass `settings.notify_sms` in (from `request.app.state`). `AwsSender.send`: raise `SendError("SMS is turned off")` for `sms` when SMS is off, as a guard. |
| `backend/app/reminders.py` | Refuse `sms` when SMS is off (422 `sms_disabled`); in the send loop, skip SMS reminders with reason `sms_disabled`. |
| `backend/app/accounts.py` | `me_view` (or `/api/me`): add `smsEnabled`. |
| `backend/app/clinician_api.py`, `backend/app/lifecycle.py` | Nothing beyond `contact_view`; check the patient detail and data export include `email`. Account deletion must clear the email. |
| `backend/app/seed.py` | Give Daniel `daniel@example.com` and consent on. |

If `add-fall-detection` is merged first, update its consent line in `queue_unwell_alerts`
(`details.get("notify_contact")` for falls) to use the same channel rule. If not, note it on that PR.

### 4. Frontend

| File | Change |
|---|---|
| `frontend/src/api/index.js` | Rename `textWhenUnwell` → `notifyWhenUnwell` in mocks, JSDoc and `saveEmergencyContact`; add `email`. Mock unwell answer (line ~178): contact alert `channel: "email"` when the contact has an email. Mock `/api/me` returns `smsEnabled: false`. |
| `frontend/src/pages/EmergencyContact.jsx` | Add an email field (type `email`, autocomplete `email`); rename the toggle and reword it from "text" to "email"; show the server's `contact_email_needed` message. |
| `frontend/src/components/EmergencyContactSection.jsx` | Show the email; reword line ~57. |
| `frontend/src/components/session/Unwell.jsx` | `texted` → `notified`; wording follows the alert's `channel`. |
| `frontend/src/pages/clinician/PatientDetail.jsx` | Show the contact email (line ~302). `ALERT_TO` (line ~848): label by channel ("Email to their emergency contact" / "Text to …"). |
| Reminder settings (grep `channel` in `frontend/src/pages`) | Hide the SMS option when `smsEnabled` is false. |
| `frontend/src/mocks/today.js`, `frontend/src/mocks/clinician.js` | Rename the flag, add `email` to Daniel, contact alert `channel: "email"`; `MOCK_REMINDERS` uses `email` only. |
| Fall branch (if merged): `components/session/SafetyCheck.jsx`, `FallCheckIn.jsx` | Reword the per-session opt-in from "text" to "email". |

### 5. Find anything missed

```sh
git grep -n -i -E "textWhenUnwell|text_when_unwell|text_contact_when_unwell|texted|\"sms\"" -- backend frontend/src frontend/test docs
```

Only `reminders.py`, `notify.py`, `models.py` and tests of the SMS-on path should still mention `sms`.

### 6. Tests

Update the existing ones (renamed flag, new field): `backend/tests/test_patient_api.py`,
`test_alerts.py`, `test_clinician_api.py`, `test_lifecycle.py`; `frontend/test/screens.test.jsx`,
`session.test.jsx`, `sessionHelp.test.jsx`, `clinician.test.jsx`, `prescription*.test.jsx`.

Add:

- `test_alerts.py`: contact with email → email alert; no email, SMS off → `skipped`; SMS on, textable
  phone → `sms`; `AwsSender` refuses SMS when off.
- `test_patient_api.py`: `invalid_email`, `contact_email_needed`, DELETE clears the email, audit masks it.
- Reminders: `sms_disabled` on PUT and at send time.
- Migration: upgrade then downgrade on a copy with data keeps the consent values.
- Frontend: email field saves; SMS reminder option hidden when `smsEnabled` is false.

### 7. Run

```sh
docker compose -f backend/docker-compose.yml up -d
alembic -c backend/alembic.ini upgrade head
alembic -c backend/alembic.ini downgrade -1
alembic -c backend/alembic.ini upgrade head
python -m pytest backend/tests -q
npm --prefix frontend test
npm --prefix frontend run build
```

Manual check: seed, sign in as `dev-margaret`, report unwell with `NOTIFY_MODE=log`; the log shows an
email to `daniel@example.com` and no SMS.

### 8. Docs and deploy settings

- `backend/README.md`: emergency-contact table row, "I feel unwell" alerts, reminders, `NOTIFY_SMS`.
- `frontend/README.md`: the contact form and fall check-in wording.
- `docs/backend-handover.md`: env table gets `NOTIFY_SMS=off`; drop `sns:Publish` from the Lambda role
  and the SNS route from "For the cloud track".
- Prod Lambda env: `NOTIFY_MODE=aws`, `NOTIFY_SMS=off`, `NOTIFY_FROM_EMAIL=<verified SES sender>`.
  SES still needs production access to email unverified contacts.
