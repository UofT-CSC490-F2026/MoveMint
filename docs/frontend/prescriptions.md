# Prescriptions

How this part of the web app behaves. Running it, the structure and the tests: [frontend/README.md](../../frontend/README.md).

Each plan item carries the clinician's prescription (backend "Prescriptions"); `lib/prescription.js`
turns it into words and into the parts of a session. Patients and the plan editor's preview use the
same words.

- **Today** shows only the exercises scheduled that day (the server decides). The route line says
  the amount ("2 sets of 10 times", "10 seconds" for one side only); the Start line adds side,
  position and load: "2 sets of 10 times · Left arm only · Sitting down · Use: Red band · about 8 minutes".
- **Sessions go part by part:** each set, and within a set each side (left, then right), or only the
  chosen side. The bar says "Set 1 of 2 · Left side". The done button says what's next ("Next: right
  side", "Next: set 2", "Finish").
- **Rest between sets:** a countdown (the clinician's `restSeconds`, or 30 s), then "Ready when you
  are". The next set never starts by itself: it starts on "I'm ready", which works sooner too. Pause
  holds the countdown; Stop keeps what was done; "I feel unwell" is always there. On camera, the
  screen says the camera is still on and nothing is recorded while resting.
- **Saved set by set:** `sets: [{ set, sides: [...] }]` plus `sides` (each side's total). The summary
  compares against every set ("5 of 6 times") and says "1 of 2 sets" when stopped early.
- **Camera:** each set is its own recording (count-in and calibration each time), uploaded with
  `set_index` and `side`. The result links to the first set's recording.
- **Plan editor:** per exercise, sets, rest (only with more than one set), days (all ticked = every
  day), and only what the exercise allows (`exercises/<id>.json`): side for exercises done on each
  side, position from its `positions`, and a load (free text with suggestions, optional kg) when
  `loads` is true. Changing the exercise drops choices the new one doesn't allow.
- **Patient page:** the plan and its history show the full prescription, e.g. "2 sets of 10 times ·
  Mon, Wed, Fri · 45 s rest".
- **Each exercise, last 12 weeks** (patient page, `components/clinician/ExerciseTrends.jsx`, from
  `getExerciseTrends()`): one bar chart per exercise of the most done in one set (on one side) each
  week, with a summary in words ("Most in one set: 12 times (week of Nov 23), from 8 in the week of
  Sep 14"). A week with nothing saved is a dashed gap, never a zero bar. Pointing at a week shows its
  numbers under the chart; "Show as table" has every week: sessions, sets, total, per set, most in
  one set, left and right for exercises done on each side, and load in kg when the clinician gave it.
- Mock mode: `?state=withSets` on Today previews two sets of arm raises and side leg raises on the left.
  Mock Today follows days of the week like the server: `?state=planChanged` puts arm raises on another
  day (so they aren't listed) and shows the plan-changed note.
- **"Your plan has changed"** on Today, above the plan, when the care team changed the plan (or set up
  the first one: "Your exercises are ready") and the change started in the last week: who changed it
  and from when ("Lee, your clinician, updated your exercises. The new plan started today."). "Got it"
  hides it on this device (`localStorage`); from `GET /api/today`'s `planChange`.
