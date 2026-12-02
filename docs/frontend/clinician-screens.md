# Clinician screens

How this part of the web app behaves. Running it, the structure and the tests: [frontend/README.md](../../frontend/README.md).

## Bulk reminders

On the patient list (`components/clinician/BulkReminder.jsx`), tick patients (the header box selects
everyone shown; with a search, only the matches), then **Send reminder…**. The check lists who will get
one and how ("Margaret, by email") and who won't and why: hasn't set up a daily reminder, a text reminder while texts are off, paused,
discharged, nothing left to do today, already had a reminder today, or no longer your patient. Nothing
is sent until **Yes, send N reminders**. Each patient gets their own daily reminder, by the channel and
to the address they chose; it counts as today's, so the scheduled one doesn't follow. The result says
how many went out; any that failed stay selected to try again. When the server's `NOTIFY_MODE` is
`off` or `log`, the check says nothing will reach patients. Every reminder is in the patient's access
history ("Sent a reminder"). Mock mode: Margaret, Harold and Priya have reminders, Ruth and Walter
don't, and Joan has done everything today.

## Clinician screens

Clinician accounts land on `/clinician/patients` (mock: lee@example.com, any 6 digits for the email code), with their
own nav: Patients, Referral codes, Settings, Help, plus Team for clinic heads. Denser than the patient app (16px body, WCAG AA).

- **Patients:** the list sorted by who needs attention, with the reason in words (felt unwell, no
  activity, low adherence, no plan); search by name and sort by column. An Age column shows "about 78"
  from the year of birth, or "Not given". **Invite a patient** emails a code from here (the same form as
  Referral codes, 14 days), for the first visit, before the patient has a page. **Waiting to join** lists
  invites not used yet, with Resend and Cancel; once someone joins, they move to the table.
- **Patient detail:** unwell reports, each saying what was sent: the email to the clinician and the
  email (or text) to the emergency contact, each sent, or not sent and why. The contact card shows their email too. Each has an Acknowledge button (the "Felt unwell" flag stays
  until every report is acknowledged, and shows how many are left), today's and upcoming plan with
  its history (who changed it, when, to what), notes (add-only, with author and time), a 28-day planned-vs-done chart with
  "Show as table", recent exercises, emergency contact.
- **First session in clinic** (on the patient's page): each exercise in the plan, introduced or
  locked at home. Camera exercises get **Record baseline**
  (`/clinician/patients/:id/baseline/:exerciseId`). The patient does the exercise on the clinician's
  computer with the same camera screens as at home, aiming for 3 good reps. The clinician then sees
  each rep as measured and chooses **Approve for home** (needs 3 usable reps) or **Record again**.
  Other exercises get **Mark as done together**, with an optional note. Mock patient Ruth has
  nothing introduced yet.
- **Recent exercises:** a camera result has **Show session**. It lists each rep as counted live
  (when, how long it took, the average and range), every message the patient was told (with
  Good/Adjust), how often tracking was lost, and whether the joint positions have arrived yet.
- **Change plan:** exercises in order (move up/down, remove, add), targets, minutes, sets, side,
  position, load, rest and days (see "Prescriptions"), a start date (today or later), and a preview
  of what the patient will see.
- **Referral codes:** create (7–90 days), a large-print handout to copy or print, expire with a
  confirmation. Printing shows only the handout. **Invite by email:** first name and email (typed twice);
  the list shows each invite as Sent, Joined, Expired or Not sent, with Resend and Cancel, and Invite again
  once one has run out (the address is forgotten by then, so it's typed again).

Next steps: bulk actions beyond reminders (for example, pausing several patients at once).
