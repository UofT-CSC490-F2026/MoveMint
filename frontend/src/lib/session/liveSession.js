// The live camera session, without any React: calibration, counting, losing and finding the person,
// and recording frames in the payload_version "1" shape (data_pipeline/README.md, "Frontend sessions").
// The screen (components/session/LiveSession.jsx) feeds it every pose result and shows what it says.
//
// The first CALIBRATION_MS of the recording is the standing calibration the pipeline expects, so
// recording starts (or restarts) with calibration: if the person moves, sits or leaves the frame,
// the calibration and the recording begin again.
import { checkFraming, spotOf, stoodStill } from "@/lib/pose/framing.js";
import { HAND_NOTICE_MS, createHandStop, bothHandsRaised } from "@/lib/pose/handStop.js";
import { getExercise } from "@/data/exercises.js";
import { COUNTERS } from "@/lib/pose/counters/index.js";
import { buildPayload, landmarkRows } from "@/lib/pose/pose.js";
import { checkStandingCalibration } from "@/lib/pose/standingCalibration.js";

export const COUNT_IN_S = 5;
export const CALIBRATION_MS = 3000;
export const LOST_AFTER_MS = 1500; // no single person this long = "I can't see you"
export const FINISH_AFTER_TARGET_MS = 4000; // reached the target: finish by itself after this
// A rep ends where it began, so walking isn't counted (it bends the knees too); same limits as
// data_pipeline/shared/rep_screen.py (torso lengths). Prototype values.
const MAX_SIZE_RATIO = 1.3;
const MAX_RETURN_TORSOS = 0.5;
const MAX_FEET_SHIFT_TORSOS = 0.35; // planted feet: leaning changes how big the torso looks, not where the feet are
const DEFAULT_ASPECT = 16 / 9;
// Drifting to one side while counting (each sit-down can shift them a little) puts them behind the corner
// cards. Setup asks for the middle 35–65% (framing.js); while counting a wider band, so it doesn't nag at the edge.
const MIDDLE_BAND = [0.25, 0.75];
const OFF_MIDDLE_MS = 2000; // standing outside the band this long (seated time doesn't count) before a reminder
const MIDDLE_REMIND_MS = 8000; // at most one reminder this often
export const MIDDLE_MESSAGE = "Step back to the middle of the screen";

/** The camera counter for an exercise (exercises/<id>.json "camera.counter", in lib/pose/counters/), or null. */
export const counterFor = (exerciseId) => COUNTERS[getExercise(exerciseId)?.camera?.counter] ?? null;
export const canTrackLive = (exerciseId, position = null) => {
  const camera = getExercise(exerciseId)?.camera;
  return Boolean(counterFor(exerciseId)) && (!position || !camera.positions || camera.positions.includes(position));
};

/** Whether a classifier verdict counts the attempt: correct, or accepted with an accommodation. */
export const attemptCounted = (assessment) =>
  (assessment.predicted_correct && !assessment.needs_review) || assessment.accepted_with_accommodation === true;

/** Which frame clock to use, chosen once per recording (same order as the capture demo). */
function timeSourceFor(meta) {
  if (Number.isFinite(meta?.captureTime)) return "captureTime";
  if (Number.isFinite(meta?.mediaTime)) return "mediaTime";
  return "performance.now";
}
function frameTime(source, now, meta) {
  if (source === "captureTime") return meta.captureTime;
  if (source === "mediaTime") return meta.mediaTime * 1000;
  return now;
}

const roundMs = (ms) => Math.round(ms * 1000) / 1000; // frame times

function sameSpot(before, after, calibrated, aspect) {
  const nearLaptop = after.torso / calibrated.torso > MAX_SIZE_RATIO;
  if (before.feet && after.feet) {
    const shift = Math.hypot((after.feet.x - before.feet.x) * aspect, after.feet.y - before.feet.y);
    if (shift / Math.max(before.torso, after.torso) <= MAX_FEET_SHIFT_TORSOS) return !nearLaptop;
  }
  const ratio = after.torso / before.torso;
  const moved = Math.hypot((after.x - before.x) * aspect, after.y - before.y) / before.torso;
  return ratio <= MAX_SIZE_RATIO && ratio >= 1 / MAX_SIZE_RATIO && moved <= MAX_RETURN_TORSOS && !nearLaptop;
}

/**
 * createLiveSession({ exerciseId, target, clock? }) → session with:
 *   startCalibration()               after the count-in
 *   frame(result, now, meta)         every pose result; returns the current view (below)
 *     fourth argument: { deferCalibration: true } keeps framing/stop gestures active without recording calibration
 *   pause() / resume()               paused frames are not recorded or counted
 *   payload(video, delegate)         the upload body, from the frames recorded so far
 *   summary()                        what happened, as plain data: each rep and each message shown (below)
 *   view                             { phase, reps, target, message, tone, calibration (0–1), lost, handStopped, events }
 * phase: "calibrating" | "exercising" | "done". tone: "good" | "adjust" (never colour alone: the screen
 * also shows a word and an icon). events (this frame only): "calibrated", "rep", "lost", "found",
 * "target", "recalibrate", "moved" (a stand-up that was really walking: not counted), "hand" (a hand is
 * up: keep holding to stop), "handdown" (lowered before that), "middle" (standing off to one side: a
 * reminder to step back to the middle; counting carries on).
 */
export function createLiveSession({
  exerciseId,
  target,
  side = null,
  clock = () => new Date(),
  requireAssessment = false,
}) {
  const definition = counterFor(exerciseId);
  if (!definition) throw new Error(`No live counter for ${exerciseId}`);
  const counter = { make: definition.create, current: null };
  let phase = "idle";
  let frames = [];
  let t0 = null;
  let timeSource = null;
  let capturedAt = null;
  let stillFrom = null;
  let lostSince = null;
  let lost = false;
  let paused = false;
  let reps = 0;
  let targetAt = null;
  let spot = null; // calibrated standing place
  let standing = null; // where they last stood, before this rep
  let standUps = 0; // every stand-up the counter saw, counted or not
  let counterHint = null;
  let offMiddleMs = 0; // standing time outside MIDDLE_BAND since last seen standing inside it
  let lastFrameT = null;
  let remindedAt = -Infinity;
  let reminding = false; // the reminder is the message on screen
  let hand = createHandStop();
  let handNoticed = false;
  let handActive = false;
  let handStopped = false;
  let sessionId = null;
  let message = definition.startMessage;
  let tone = "adjust";
  let calibration = 0;
  // The session as plain data, on the recording's clock (ms since its first frame, like the frames' t_ms).
  let calibratedAt = null;
  let repLog = [];
  let feedbackLog = [];
  let incompleteLog = []; // attempts the classifier didn't count, with the cue shown for each
  let formState = requireAssessment ? "checking" : null;
  let baselineReps = 0;
  const assessedAttempts = new Set();

  const at = (t) => Math.round(t - t0);
  function note(t, text, noteTone) {
    const last = feedbackLog.at(-1);
    if (last?.text === text) return;
    feedbackLog.push({ atMs: at(t), text, tone: noteTone });
  }

  const view = (events = []) => ({
    phase,
    reps,
    target,
    message,
    tone,
    calibration,
    lost,
    paused,
    handStopped,
    formState,
    baselineReps,
    events,
  });

  function restartCalibration(reason) {
    frames = [];
    t0 = null;
    stillFrom = null;
    calibration = 0;
    message = reason;
    tone = "adjust";
  }

  function record(result, t) {
    const single = result.landmarks.length === 1;
    frames.push({
      t_ms: roundMs(t - t0),
      n_poses: result.landmarks.length,
      image: single ? landmarkRows(result.landmarks[0]) : null,
      world: single ? landmarkRows(result.worldLandmarks[0]) : null,
    });
  }

  // Safety gestures stay active while calibration recording waits for its spoken instruction.
  function checkHand(points, t, events) {
    const raised = hand.update(bothHandsRaised(points), t);
    handActive = raised.startedAt !== null;
    if (phase === "calibrating" && handActive) {
      restartCalibration(handNoticed ? "Keep both hands up to stop" : definition.startMessage);
    }
    if (raised.done) {
      if (t0 !== null) {
        const cut = roundMs(raised.startedAt - t0);
        frames = frames.filter((frame) => frame.t_ms < cut);
      }
      handStopped = true;
      phase = "done";
      return true;
    }
    if (!handNoticed && raised.held >= HAND_NOTICE_MS) {
      handNoticed = true;
      message = "Keep both hands up to stop";
      tone = "adjust";
      if (t0 !== null) note(t, message, tone);
      events.push("hand");
    } else if (handNoticed && raised.startedAt === null) {
      handNoticed = false;
      message = phase === "calibrating" ? definition.startMessage : "Keep going";
      tone = phase === "calibrating" ? "adjust" : "good";
      if (t0 !== null) note(t, message, tone);
      events.push("handdown");
    }
    return false;
  }

  return {
    get view() {
      return view();
    },
    get frameCount() {
      return frames.length;
    },

    startCalibration() {
      phase = "calibrating";
      sessionId = crypto.randomUUID();
      counter.current = counter.make(side);
      restartCalibration(definition.startMessage);
      return view();
    },

    frame(result, now, meta = {}, { deferCalibration = false } = {}) {
      if (phase !== "calibrating" && phase !== "exercising") return view();
      if (paused) return view();
      timeSource ??= timeSourceFor(meta);
      const t = frameTime(timeSource, now, meta);
      const events = [];
      const single = result.landmarks.length === 1;
      const world = single ? result.worldLandmarks[0] : null;

      if (checkHand(single ? result.landmarks[0] : null, t, events)) return view(events);

      if (phase === "calibrating") {
        if (handActive) return view(events); // stop instruction takes priority over framing; record a fresh still pose afterward
        const framing = checkFraming(result);
        if (!framing.ok) {
          if (!single) {
            lostSince ??= t;
            if (!lost && t - lostSince >= LOST_AFTER_MS) {
              lost = true;
              events.push("lost");
            }
          } else lostSince = null;
          if (message !== framing.message) events.push("framing");
          if (t0 !== null) events.push("recalibrate");
          restartCalibration(framing.message);
          return view(events);
        }
        lostSince = null;
        if (lost) {
          lost = false;
          events.push("found");
        }
        if (!definition.inStartPosition(world)) {
          if (t0 !== null) events.push("recalibrate");
          restartCalibration(definition.notInStartMessage);
          return view(events);
        }
        if (deferCalibration) return view(events);
        const here = spotOf(result.landmarks[0]);
        if (stillFrom && !stoodStill(stillFrom, here)) {
          events.push("recalibrate");
          restartCalibration("Stay still for a moment");
          return view(events);
        }
        stillFrom ??= here;
        if (t0 === null) {
          t0 = t;
          capturedAt = clock().toISOString(); // when these frames began (calibration may have restarted)
        }
        record(result, t);
        calibration = Math.min(1, (t - t0) / CALIBRATION_MS);
        message = "Hold still…";
        tone = "good";
        if (t - t0 >= CALIBRATION_MS) {
          const calibrationFrames = frames.filter((frame) => Math.round(frame.t_ms) < CALIBRATION_MS);
          const checked = checkStandingCalibration(calibrationFrames);
          if (!checked.ok) {
            events.push("recalibrate");
            restartCalibration(checked.message);
            return view(events);
          }
          phase = "exercising";
          spot = here;
          standing = here;
          message = "Now begin";
          calibratedAt = at(t);
          counter.current.calibrate?.(
            calibrationFrames.map((frame) =>
              frame.world.map(([x, y, z, visibility, presence]) => ({ x, y, z, visibility, presence })),
            ),
          );
          counter.current.update(world, t - t0); // anchor limb counters in the calibrated rest pose
          note(t, message, tone);
          events.push("calibrated");
        }
        return view(events);
      }

      // exercising
      record(result, t);
      if (!single) {
        lostSince ??= t;
        if (!lost && t - lostSince >= LOST_AFTER_MS) {
          lost = true;
          message = "I can’t see you. Step back into view.";
          tone = "adjust";
          note(t, message, tone);
          events.push("lost");
        }
        return view(events);
      }
      lostSince = null;
      if (lost) {
        lost = false;
        message = "I can see you again";
        tone = "good";
        note(t, message, tone);
        events.push("found");
      }
      const points = result.landmarks[0];

      const here = spotOf(points);
      const aspect = meta.width > 0 && meta.height > 0 ? meta.width / meta.height : DEFAULT_ASPECT;
      const seenBefore = standUps;
      standUps = counter.current.update(world, t - t0);
      const stoodUp = standUps > seenBefore;
      const inPlace = !stoodUp || sameSpot(standing, here, spot, aspect);
      if (counter.current.atStart) standing = here;
      if (!inPlace) {
        message = "Go back to your spot, so I can count";
        tone = "adjust";
        note(t, message, tone);
        events.push("moved");
      } else if (stoodUp && reps < target) {
        if (requireAssessment) {
          events.push("attempt");
          if (formState !== "incorrect") {
            message = "Checking your movement. This attempt has not been counted yet.";
            tone = "adjust";
            formState = "checking";
          }
        } else {
          reps += 1;
          events.push("rep");
          message = reps >= target ? `${reps}. That’s all ${target}. Well done!` : `${reps}`;
          tone = "good";
          const previous = repLog.at(-1)?.atMs ?? calibratedAt;
          repLog.push({ rep: reps, atMs: at(t), durationMs: at(t) - previous });
          note(t, message, tone);
        }
      }
      if (requireAssessment && formState === "incorrect" && !handNoticed && !events.includes("moved")) {
        message = "Count paused. Adjust your movement and try again.";
        tone = "adjust";
      }
      const hint = counter.current.hint ?? null;
      if (hint && !handNoticed && !events.some((event) => ["rep", "attempt", "moved"].includes(event))) {
        message = hint;
        tone = "adjust";
        if (counterHint !== hint) {
          note(t, message, tone);
          events.push("side");
        }
      } else if (!hint && counterHint && message === counterHint) {
        message = "Keep going";
        tone = "good";
      }
      counterHint = hint;
      // Off to one side: remind them, but keep counting. Only measured while standing, since sitting down
      // onto a chair can move the hips sideways.
      const dt = lastFrameT === null ? 0 : Math.max(0, t - lastFrameT);
      lastFrameT = t;
      if (counter.current.atStart) {
        const inMiddle = here.x >= MIDDLE_BAND[0] && here.x <= MIDDLE_BAND[1];
        offMiddleMs = inMiddle ? 0 : offMiddleMs + dt;
        if (inMiddle && reminding) {
          reminding = false;
          if (events.length === 0 && !handNoticed && formState !== "incorrect") {
            message = "Keep going";
            tone = "good";
          }
        }
      }
      const busy = events.some((event) => ["rep", "moved", "hand", "handdown", "found"].includes(event)) || handNoticed;
      if (!busy && offMiddleMs >= OFF_MIDDLE_MS && t - remindedAt >= MIDDLE_REMIND_MS) {
        remindedAt = t;
        reminding = true;
        message = MIDDLE_MESSAGE;
        tone = "adjust";
        note(t, message, tone);
        events.push("middle");
      }
      if (reps >= target && targetAt === null) {
        targetAt = t;
        events.push("target");
      }
      if (targetAt !== null && t - targetAt >= FINISH_AFTER_TARGET_MS) phase = "done";
      return view(events);
    },

    assessAttempt(rep) {
      const assessment = rep.assessment ?? {};
      if (
        !requireAssessment ||
        phase !== "exercising" ||
        paused ||
        reps >= target ||
        assessedAttempts.has(rep.rep_index)
      )
        return view();
      if (assessment.status === "calibration_reference") {
        assessedAttempts.add(rep.rep_index);
        baselineReps = Math.min(3, baselineReps + 1);
        if (formState !== "incorrect") {
          formState = "reference";
          message =
            baselineReps >= 3
              ? "Baseline ready. Keep going — your next repetitions count toward your target."
              : `Learning your movement: ${baselineReps} of 3 baseline repetitions. These do not count toward your target.`;
          tone = "adjust";
        }
        return view();
      }
      if (
        (assessment.heuristic_review_required && assessment.heuristic_review_status !== "complete") ||
        assessment.status !== "assessed" ||
        typeof assessment.predicted_correct !== "boolean"
      ) {
        if (formState !== "incorrect") {
          formState = "checking";
          message = assessment.message ?? "This attempt could not be checked yet. Your count is on hold.";
          tone = "adjust";
        }
        return view();
      }
      assessedAttempts.add(rep.rep_index);
      if (!attemptCounted(assessment)) {
        formState = "incorrect";
        message = "Count paused. Adjust your movement and try again.";
        tone = "adjust";
        targetAt = null;
        return view(["form_incorrect"]);
      }
      reps += 1;
      formState = "correct";
      message = reps >= target ? `${reps}. That is all ${target}. Well done!` : `${reps}. Movement checked.`;
      tone = "good";
      const previous = repLog.at(-1)?.atMs ?? calibratedAt;
      const atMs = Math.max(previous, Math.round(rep.end_ms));
      repLog.push({ rep: reps, atMs, durationMs: atMs - previous });
      return view(["rep"]);
    },

    formUnavailable(reason) {
      if (requireAssessment && formState !== "incorrect") {
        formState = "unavailable";
        message =
          reason === "assessment_timeout"
            ? "Movement checking is taking too long. Your count is on hold."
            : "Form checking is unavailable. Your count is on hold.";
        tone = "adjust";
      }
      return view();
    },

    pause() {
      paused = true;
      return view();
    },
    resume() {
      paused = false;
      lostSince = null;
      hand = createHandStop();
      handNoticed = false;
      lastFrameT = null; // paused time isn't time spent off to one side
      return view();
    },
    finish() {
      phase = "done";
      return view();
    },

    /** Log an attempt the classifier checked and didn't count (any mode), once per attempt. */
    noteAttempt(rep) {
      const assessment = rep.assessment ?? {};
      if (
        phase !== "exercising" ||
        assessment.status !== "assessed" ||
        typeof assessment.predicted_correct !== "boolean" ||
        attemptCounted(assessment) ||
        incompleteLog.some((entry) => entry.repIndex === rep.rep_index)
      )
        return;
      incompleteLog.push({ repIndex: rep.rep_index, atMs: Math.max(0, Math.round(rep.end_ms ?? 0)) });
    },

    /** Attach a cue shown to the patient to its incomplete attempt, including when sound is off. */
    noteCoaching(cue) {
      const entry = incompleteLog.find((item) => item.repIndex === cue.repIndex);
      if (!entry || entry.cue) return Boolean(entry);
      entry.cue = cue.text;
      if (cue.heuristic) entry.issue = cue.heuristic;
      return true;
    },

    /**
     * What happened, as plain data (saved with the result, small enough to keep and show anywhere):
     * { version: 1, recordingId, calibrationMs, liveReps, reps: [{ rep, atMs, durationMs }],
     *   feedback: [{ atMs, text, tone }], incomplete: [{ repIndex, atMs, cue?, issue? }] }. Times are on the recording's clock; durationMs is since the
     * previous rep (the first: since counting started). Only the exercise itself, not calibration.
     */
    summary() {
      return {
        version: 1,
        recordingId: sessionId,
        calibrationMs: calibratedAt === null ? null : CALIBRATION_MS,
        liveReps: reps,
        reps: repLog.map((entry) => ({ ...entry })),
        feedback: feedbackLog.map((entry) => ({ ...entry })),
        incomplete: incompleteLog.map((entry) => ({ ...entry })),
      };
    },

    /** The POST /api/sessions body. calibrationMs only when calibration finished. */
    payload(video, delegate) {
      const payload = buildPayload({
        sessionId,
        exerciseId,
        cameraView: getExercise(exerciseId)?.camera?.view ?? "front",
        capturedAt,
        calibrationMs: phase === "calibrating" ? null : CALIBRATION_MS,
        frames,
        video,
        delegate,
        timeSource,
        liveRepEstimate: reps,
      });
      return side ? { ...payload, side } : payload;
    },
  };
}
