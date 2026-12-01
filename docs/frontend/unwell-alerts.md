# "I feel unwell" alerts

How this part of the web app behaves. Running it, the structure and the tests: [frontend/README.md](../../frontend/README.md).

- **The emergency contact page** has the contact's email (optional) and a switch: "Yes, email Daniel when
  I press 'I feel unwell'". It's off until the patient chooses it, and needs the email (unless texts are
  on, when it says "text" for a contact without one). The page shows the exact message that would be
  sent, and says nothing else about their health is sent. Help says whether the contact will be told.
- **The "Stop and sit down" screen** says exactly who was told, from each alert's status. For example:
  - "We emailed Lee, your clinician, ..."
  - "We sent Daniel an email ..." (or "a text", when that's how it went)
  - "We are still trying to tell Lee" when the email failed
  - "will see it, but they are not told right away" when nothing was sent

  It never claims someone was told when they weren't.
- **Mock mode** behaves as if sending is on and texts are off (`smsEnabled: false`).
