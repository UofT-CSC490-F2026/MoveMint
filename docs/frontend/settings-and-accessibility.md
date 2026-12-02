# Settings, text size and accessibility

How this part of the web app behaves. Running it, the structure and the tests: [frontend/README.md](../../frontend/README.md).

## Settings

`/settings`, in the nav for patients and clinicians (Today, My Progress, **Settings**, Help /
Patients, Referral codes, **Settings**, Help). Help is back to being help: what to do if unwell, the
emergency contact, and a "Looking for settings?" link. Signed out, text size and colours stay on Help.

- **Patients:** daily reminder, emergency contact, your care team, text size and colours (and the
  exercise screen), time zone, name, year of birth, email, your information (free accounts also choose
  whether their recordings may train MoveMint), sign out.
- **Clinicians:** unwell alert email, name, email, time zone (the times in their alert emails), text size
  and colours, sign out.
- No password or sign-in app sections: everyone signs in with an email code.
- **Your name** (everyone): `PUT /api/me/name`; everywhere the app shows it updates at once.
- **Your email** (everyone): the one they sign in with. Step 1, the new email: Cognito
  `UpdateUserAttributes` sends a 6-digit code to it. Step 2, the code: `VerifyUserAttribute` confirms it.
  Until then the screen says they still sign in with the old email and their codes still go there, and
  Cancel leaves the old email in place; once the code is right, it says to sign in with the new one from
  now on. The user pool configures `user_attribute_update_settings` with
  `attributes_require_verification_before_update = ["email"]` in `infra/modules/app/auth.tf` to preserve
  the old sign-in until verification. Existing deployments need that Terraform change applied before
  relying on this behaviour. See [Cognito's attribute-update settings](https://docs.aws.amazon.com/cognito-user-identity-pools/latest/APIReference/API_UserAttributeUpdateSettingsType.html).
  "Send the code again" calls `GetUserAttributeVerificationCode`. A taken email or a wrong code is said
  plainly. Not with the dev token. It says sign-in codes go to this email. For clinicians, it says this
  isn't where unwell alerts go. Sign-in design: [accounts-and-clinics.md](../accounts-and-clinics.md).
- **Unwell alerts** (clinicians): where "I feel unwell" emails go. Typed twice to catch typos. With
  none set, it says plainly that they won't be emailed. `GET`/`PUT /api/me/alert-email`.

## Text size, colours and accessibility

**Text size and colours** (Settings when signed in; Help when signed out):
- **Text size:** Standard, Large (112.5%) or Largest (125%). Every size is in `rem`, so the whole
  layout scales evenly, on top of the browser's own text size.
- **Colours:** Standard, or **High contrast**: brighter background, near-black ink, solid lines, never
  pure black on pure white. Until the person chooses, colours follow the computer's "increase
  contrast" setting (`prefers-contrast: more`).
- **Exercise screen** (patients, in Settings): words on screen (can be hidden only while sound is on,
  so there is always some feedback), sound, and the camera view's drawings: the skeleton over the joints
  and the body outline to stand inside, each shown or hidden on its own.
- Choices apply at once, are kept on this device (`localStorage`, `lib/display.js`), and are applied
  before the first paint.

**Checked by `test/a11y.test.jsx`** (`npm test`):
- Every text and background colour pair the screens use is at least 7:1 (WCAG AAA) in both themes.
  Mint and vermilion were darkened slightly to get there: mint `#055443`, vermilion `#942c0e`.
- axe-core finds no problems on every patient and clinician screen, including a whole session and the
  unwell screen. Colour contrast is left to the check above, because jsdom can't render.
- The settings apply, are saved, and follow the computer's setting.

**Still to check by hand** before a demo or release:
1. **200% zoom** (Ctrl/Cmd +) and **Largest** text on every patient screen: nothing cut off, no
   sideways scrolling.
2. **Keyboard only:** Tab through Today, a tap-to-count session and the unwell screen. Focus is always
   visible, and everything can be reached and used.
3. **A real screen reader** (VoiceOver: Cmd+F5): headings make sense, counts and messages are announced.
4. **On a tablet or phone:** every button is easy to hit, at least 48 px.
5. **Reduce motion** turned on in the OS: no animations; the route line and count pulse are still.
