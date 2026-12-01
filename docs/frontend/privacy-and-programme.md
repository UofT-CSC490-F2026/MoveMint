# Privacy and programme screens

How this part of the web app behaves. Running it, the structure and the tests: [frontend/README.md](../../frontend/README.md).

**Patients, in Settings:**
- **Daily reminder:** one message a day at a chosen time (6 a.m. to 9 p.m.), by email. Text is offered
  only when `GET /api/me` says `smsEnabled`; a text reminder saved earlier asks for an email instead.
- **Your information:**
  - **Who has seen your information** (`/settings/history`): every look or change, in plain words, for
    example "Lee, your clinician, looked at your exercises and progress".
  - **Download my information:** everything as a JSON file.
  - **Delete my account** (`/settings/delete`): says what goes and what's kept, and needs a tick. It
    deletes the MoveMint data first, then the Cognito login (`DeleteUser`, with their own token),
    then shows Welcome with a message. If the first step fails, nothing is deleted.
- **Text size and colours** are saved to the account when signed in, and the account's choices apply
  at sign-in, so they follow the person to other computers.

**Patients, on Today:** a paused or discharged patient sees why, from the server, and nothing to start.
Preview in mock mode with `?state=paused`.

**Clinicians:**
- **Patient list:** "Up from 62%", "Down from 71%" or "Same as last week" under This week, as an arrow
  plus words. Paused and discharged patients are labelled.
- **Patient page:**
  - **Programme:** pause or discharge (each with an optional reason), resume, or move to another
    clinician. Each asks first. After a move, the patient leaves your list.
  - **Access history:** who opened or changed this patient's information. It loads only when opened,
    because opening it is recorded too.
  - **"Updated …"** shows when the page's data was read.
