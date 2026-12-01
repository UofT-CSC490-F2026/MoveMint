# Email-only alerts (Option B): steps for an agent

**Code done (2026-11-29)** on `add-fall-detection`, fall alerts included (steps 1–8 below, checked by hand
in `NOTIFY_MODE=log`). **Left: the AWS setup** at the end of this file, for the cloud track.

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

## Steps (done)

The record of the code change. Step 1 was skipped: the work went onto `add-fall-detection`.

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
| `frontend/src/components/settings/EmergencyContactSection.jsx` | Show the email; reword line ~57. |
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

## AWS setup (to do)

Nothing here is in Terraform yet: the API Lambda and its migrate Lambda belong to the cloud track (see
`docs/backend-handover.md`). Region as the handover: `us-east-2`. Do these in order; 1 and 2 can start now,
because production access takes AWS up to a day or more to review.

### 1. SES sender

- Verify a sender identity in SES, in the Lambda's region. A domain is better than a single address
  (DKIM, and any `alerts@` or `noreply@` address works):

  ```sh
  aws sesv2 create-email-identity --email-identity <domain> --region us-east-2
  ```

  Add the three DKIM CNAME records it returns to the domain's DNS, then wait for `VerifiedForSendingStatus: true`
  (`aws sesv2 get-email-identity --email-identity <domain>`). The same identity sends Cognito's sign-in
  codes and invites, so it may already exist.
- Pick the sender address, e.g. `alerts@<domain>`. It becomes `NOTIFY_FROM_EMAIL`.

### 2. SES production access

In the SES sandbox, mail only reaches verified addresses, and emergency contacts never are. Request it
(console: SES → Account dashboard → Request production access, or):

```sh
aws sesv2 put-account-details --region us-east-2 --production-access-enabled --mail-type TRANSACTIONAL \
  --website-url https://<app domain> \
  --use-case-description "Transactional email only: sign-in codes, clinic invites, daily exercise reminders the \
patient turns on, and safety alerts to a clinician and to an emergency contact the patient named and agreed to. \
No marketing. Bounces and complaints are monitored in CloudWatch."
```

Until it's granted, verify each test inbox (`aws sesv2 create-email-identity --email-identity <test address>`)
to try the flow.

### 3. Lambda settings

On **both** the API Lambda and the migrate Lambda (the migrate one runs `send-alerts` and `send-reminders`,
and reads the same settings):

| Variable | Value |
|---|---|
| `NOTIFY_MODE` | `aws` |
| `NOTIFY_SMS` | `off` |
| `NOTIFY_FROM_EMAIL` | the sender from step 1 |
| `APP_URL` | the app's public address, no trailing slash (invites refuse to send without it in `aws` mode) |

A bad `NOTIFY_SMS` value (anything but `on` or `off`) stops the app at start-up, on purpose.

### 4. IAM

Add to both Lambda roles:

```json
{ "Effect": "Allow", "Action": "ses:SendEmail",
  "Resource": "arn:aws:ses:us-east-2:<account>:identity/<domain>" }
```

No `sns:Publish`: with `NOTIFY_SMS=off` the code never calls SNS.

### 5. Network

The Lambdas run in the VPC with no NAT and only the S3 gateway endpoint, so SES isn't reachable yet. Add
an SES interface endpoint in the Lambdas' subnets, as the handover does for Polly:

- Service: the SES API endpoint for the region (`com.amazonaws.us-east-2.email`). The code calls the SES
  v1 API (`boto3.client("ses").send_email`); check in the VPC console that this endpoint serves it. If
  not, switch `AwsSender` to `sesv2` (`send_email` with `Content.Simple`) rather than adding a NAT.
- Private DNS on; its security group allows 443 from the Lambdas' group.
- Cost: an interface endpoint is about US$7 a month per AZ, like Polly's.

Without it, nothing is emailed: every alert fails and `send-alerts` keeps retrying it. Reports stay quick
all the same: during a report each alert gets one try (2 s to connect, 3 s to read), and no new send starts
after 4 seconds (`notify.SEND_BUDGET`), so a report answers in under about 10 seconds, inside the app's
15-second limit for a fall report. Alerts not tried stay `pending` for `send-alerts`, which uses longer
timeouts and up to 3 attempts. Add the endpoint before setting `NOTIFY_MODE=aws`.

### 6. Schedules

EventBridge Scheduler (or rules) invoking the migrate Lambda with these payloads:

| Payload | Every |
|---|---|
| `{"command": "send-alerts"}` | 5 minutes |
| `{"command": "send-reminders"}` | 15 minutes |
| `{"command": "forget-invites"}` | day |

The scheduler's role needs `lambda:InvokeFunction` on the migrate Lambda.

### 7. Check it

1. Run migrations (`{"command": "upgrade"}`); `{"command": "current"}` should say `0022`.
2. Sign in as a test patient whose emergency contact email is an inbox you can read (verified, while in
   the sandbox). Turn on "Email them if you feel unwell".
3. Press "I feel unwell". The screen should say who was emailed. In the clinician's patient detail, both
   alerts say `sent`; both emails arrive.
4. Start a camera session with the fall opt-in ticked, use `?debugFall=1`, and let the check-in time
   out. Both emails arrive, the contact's with the subject "MoveMint: possible fall for <name>".
5. In CloudWatch logs, no `Alert ... failed` warnings, and nothing mentions SNS.

### 8. After launch

- Watch SES bounce and complaint rates (SES → Reputation metrics). AWS can pause sending if they climb,
  which would stop sign-in codes too. A CloudWatch alarm on `Reputation.BounceRate` above 5% is enough
  to start.
- To turn texts on later: `NOTIFY_SMS=on`, `sns:Publish`, an SNS route from the VPC, and an origination
  number for Canada. No code change.
