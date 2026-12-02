# Camera exercise and the possible fall check-in

How this part of the web app behaves. Running it, the structure and the tests: [frontend/README.md](../../frontend/README.md).

## Possible fall check-in (prototype)

Home camera exercise subscribes to the existing MediaPipe stream using
`lib/pose/fallDetection.js`; no extra model, camera capture, or video upload is added.
It looks for rapid downward image-space hip travel (scaled by recent upright torso
length), a strongly tilted torso, and a lowered posture sustained for one second.
It runs during the live camera screen's calibration and active exercise, including while the calibration instruction speaks. It is disabled during
pauses, count-in, setup, rest, manual counting, and clinician baseline capture.
Missing/multiple/low-confidence poses or frame gaps over 500 ms clear the candidate;
tracking loss alone never confirms a fall. Being seen going down (hips below standing,
tipped over or foreshortened) and then not seen for 10 s does open the check-in, which
can be answered by voice from out of view (`lost_after_going_down` in `lib/pose/fallDetection.js`). World landmarks are hip-centred and
are not used as a global hip-height trajectory.

A detection stops counting and coaching and shows and speaks an “Are you okay?”
check-in. “I'm okay” ends the set early with the existing summary/upload flow.
The question is short and repeated every 30 seconds, held off for 8 seconds after the patient is heard
talking. The patient can press a button or say “I'm okay” or
“help” (`lib/speech/voiceAnswer.js`, the browser's speech recognition, listening only during the check-in
and paused while the app is talking; “not okay”, “hurt”, “no” and the like count as help). With
`?debugFall=1`, everything recognised is logged to the console as `[voice]` lines. The
microphone is requested when the patient presses “I'm ready” on the safety screen. Without speech
recognition (Firefox) or with the microphone blocked, the buttons and timer still work. Chrome and
Edge send the audio to their own speech service; nothing is recorded or sent to MoveMint.
“I need help” or no response within 90 seconds calls `POST /api/alerts/fall` and
stops the camera. Telling the emergency contact requires a separate, unchecked-by-default
opt-in on that session's safety screen; the "I feel unwell" preference is independent. The opt-in
says "email" (or "text" when texts are on and the contact has no email), and the check-in says the
same. It's offered only when the contact can be reached; otherwise the screen says to add their email
in Settings (`lib/contactChannel.js`).
Actual notifications use the backend's existing notification mode and outbox.
Failed report saves offer retry with the same event ID. Mock mode saves a local
report and explicitly reports that no real alert was sent.

**Evaluation** (`npm run fall:replay`; `scripts/fall-replay.js` replays recordings frame by frame
as the app would; `test/fallReplay.test.jsx` guards the results on a machine that has the recordings.
They are git-ignored, so CI skips that check):

- Normal exercise: 24 of the team's own recorded sit-to-stand sessions (20.6 min, local `data/frontend/landing`):
  no fall flagged; the closest was a 1.1 s lean in the chair (lying limit 2 s).
- UR Fall Detection Dataset, front camera (`python -m data_pipeline.fall_videos --download --download-model`;
  CC BY-NC-SA 4.0, kept under the git-ignored `data/external/`): clips stop
  0.1–2 s after the person lands, so as recorded 6 of 30 falls are caught (fast drop). Continued
  10 s by repeating the last frame (the person stays down): 28 of 30, by fast drop (7, median
  0.9 s after landing), lying (4, 2.0 s) or out of view (17, 10.3 s). Missed: a fall ending
  sitting upright on the floor (looks like sitting in a chair), and one barely tracked.
- UR Fall everyday activities: none of the 24 that never lie down is flagged as recorded (one,
  bending over in a dark room and then untracked, is flagged when continued). 10 of the 16 that
  lie down on purpose are flagged: posture can't tell lying down from having fallen; the
  check-in resolves it.

The detector is a prototype, not a validated safety monitor. It may miss slow,
front/back, occluded or out-of-frame falls and can confuse other movements with
falls. Thresholds need evaluation with varied cameras and real exercise recordings,
including ordinary sitting, bending, incorrect reps and safe recorded fall datasets.
Do not ask participants to perform falls. MoveMint does not call emergency services.

## Camera exercise

Every exercise with `camera` in `exercises/<id>.json` (sit to stand, shoulder abduction, side leg raise)
has a live counter in `lib/pose/counters/`; the patient can always switch to tapping instead. After the
safety check and camera setup, `components/session/LiveSession.jsx`
runs the exercise; the logic is in `lib/session/liveSession.js` (no React, tested frame by frame).

- **Finding the spot:** a body outline follows the person left and right, dashed until they are in
  place, then solid. The whole body must be in view, with the hips near the middle of the picture
  (35–65% across), so the corner cards never cover the person. One
  instruction at a time (`lib/pose/framing.js`): step back, come closer, step left/right, or change the
  laptop angle (screen forward/back when the body would fit but is cut off, or when the camera looks
  more than 20° up or down; a level table when it leans sideways).
- **Count-in:** 5 to 1, shown large and spoken. Pause holds it; Carry on starts again from 5.
- **Calibration:** 3 s standing tall and still (one person, whole body in frame, knees straight,
  hips not drifting, not getting bigger or smaller in the picture). If they move, sit or step out, it says why and starts again. These 3 s are
  the start of the recording, as the pipeline expects (`calibration: {start_ms: 0, end_ms: 3000}`).
- **Live view:** the count in 96px "X of N" with a pulse and the number spoken; one message at a
  time with a Good/Adjust word and icon; "Camera on" always shown; Pause, Stop (asks first),
  "I feel unwell", sound on/off and "Turn camera off" (switches to tapping) always there. If no one
  is seen for 1.5 s it stops counting and says so; a camera failure offers tapping instead.
  Standing outside the middle 25–75% for 2 s while counting gets "Step back to the middle of the screen"
  (at most every 8 s); counting carries on.
- **Walking doesn't count:** a stand-up counts when the feet stayed planted (leaning forward or back
  changes how big the torso looks, not where the feet are). When the feet aren't seen, it must end
  where it began, at the same size and place in the picture. Either way, not right up at the laptop;
  otherwise "Go back to your spot, so I can count". The
  pipeline checks each rep the same way (`data_pipeline/shared/rep_screen.py`): walking is kept but
  marked `moved_from_spot` and not usable. Neither tells a squat from a sit-to-stand.
- **Raised hands:** both hands held above the head for 1.5 s stop the session, as well as the Stop button
  (never instead of it). Lowering either hand carries on. The raised hands are left out of the recording.
- The outline, angle, walking and hand limits were tuned on the team's own recordings; tuning them
  across more people, rooms and laptops is a next step.
- **Finishing:** 4 s after the target it ends by itself. The camera turns off.
- **What's sent:** never video. The joint positions (`payload_version` 1, about 5 MB a minute as
  JSON, gzipped by the browser; the API caps the unpacked size at `MAX_BODY_BYTES`) upload to
  `POST /api/sessions` in the background while the patient answers "How did that feel?".
  The result (`POST /api/results`) then carries:
  - `liveSummary`: each rep (`rep`, `atMs`, `durationMs`) and each message shown (`atMs`, `text`,
    `tone`), on the recording's clock
  - `recordingId`: the recording's `session_id`
  - `sessionId`: once the upload has gone through

  Save waits up to 15 s for the upload. If it fails or is slow, the result is saved anyway and the
  upload is tried again when Today opens (`lib/session/pendingUploads.js`). Pending uploads are kept in memory only, so no joint data is stored on the device; a
  recording still waiting when the tab closes is lost; the count and summary never are. The patient
  sees their live count, not the server's measures: those are for the care team.

Exercises not introduced in clinic yet (`status: "locked"` from `/api/today`) show on Today as
dashed stops with a lock and "In clinic first". They aren't counted in "X of N done" and are never
the next one to start. If nothing is ready, Today says the care team will show them first. Opening
one directly, or the server refusing its result (`needs_baseline`), shows "Your care team will show
you this one first". Preview in mock mode with `?state=someLocked` or `?state=newPatient`.

Form feedback during the exercise: [live-feedback.md](live-feedback.md).
