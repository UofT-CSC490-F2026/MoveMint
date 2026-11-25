// The live camera session, without any React: calibration, counting, losing and finding the person,
// and recording frames in the payload_version "1" shape (a2/pipelines/README.md, "Frontend sessions").
// The screen (components/session/LiveSession.jsx) feeds it every pose result and shows what it says.
//
// The first CALIBRATION_MS of the recording is the standing calibration the pipeline expects, so
// recording starts (or restarts) with calibration: if the person moves, sits or leaves the frame,
// the calibration and the recording begin again.
import { checkFraming } from "./framing.js";
import { STANDING_MIN_DEG, buildPayload, createRepCounter, kneeAngle, landmarkRows } from "./pose.js";

export const COUNT_IN_S = 5;
export const CALIBRATION_MS = 3000;
export const LOST_AFTER_MS = 1500; // no single person this long = "I can't see you"
export const FINISH_AFTER_TARGET_MS = 4000; // reached the target: finish by itself after this
const STILL_LIMIT = 0.04; // how far the hips may drift during calibration (fraction of the picture)

const HIPS = [23, 24];

/** Rep counters by exercise. Only exercises with a live counter can be tracked by camera. */
const COUNTERS = { sit_to_stand: createRepCounter };
export const canTrackLive = (exerciseId) => Boolean(COUNTERS[exerciseId]);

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

const hipMiddle = (points) => ({ x: (points[HIPS[0]].x + points[HIPS[1]].x) / 2, y: (points[HIPS[0]].y + points[HIPS[1]].y) / 2 });

/**
 * createLiveSession({ exerciseId, target, clock? }) → session with:
 *   startCalibration()               after the count-in
 *   frame(result, now, meta)         every pose result; returns the current view (below)
 *   pause() / resume()               paused frames are not recorded or counted
 *   payload(video, delegate)         the upload body, from the frames recorded so far
 *   summary()                        what happened, as plain data: each rep and each message shown (below)
 *   view                             { phase, reps, target, message, tone, calibration (0–1), lost, events }
 * phase: "calibrating" | "exercising" | "done". tone: "good" | "adjust" (never colour alone: the screen
 * also shows a word and an icon). events (this frame only): "calibrated", "rep", "lost", "found",
 * "target", "recalibrate".
 */
export function createLiveSession({ exerciseId, target, clock = () => new Date() }) {
  if (!canTrackLive(exerciseId)) throw new Error(`No live counter for ${exerciseId}`);
  const counter = { make: COUNTERS[exerciseId], current: null };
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
  let sessionId = null;
  let message = "Stand tall and still beside your chair";
  let tone = "adjust";
  let calibration = 0;
  // The session as plain data, on the recording's clock (ms since its first frame, like the frames' t_ms).
  let calibratedAt = null;
  let repLog = [];
  let feedbackLog = [];

  const at = (t) => Math.round(t - t0);
  function note(t, text, noteTone) {
    const last = feedbackLog.at(-1);
    if (last?.text === text) return;
    feedbackLog.push({ atMs: at(t), text, tone: noteTone });
  }

  const view = (events = []) => ({ phase, reps, target, message, tone, calibration, lost, paused, events });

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
      t_ms: Math.round((t - t0) * 1000) / 1000,
      n_poses: result.landmarks.length,
      image: single ? landmarkRows(result.landmarks[0]) : null,
      world: single ? landmarkRows(result.worldLandmarks[0]) : null,
    });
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
      counter.current = counter.make();
      restartCalibration("Stand tall and still beside your chair");
      return view();
    },

    frame(result, now, meta = {}) {
      if (phase !== "calibrating" && phase !== "exercising") return view();
      if (paused) return view();
      timeSource ??= timeSourceFor(meta);
      const t = frameTime(timeSource, now, meta);
      const events = [];
      const single = result.landmarks.length === 1;
      const world = single ? result.worldLandmarks[0] : null;
      const knee = kneeAngle(world);

      if (phase === "calibrating") {
        const framing = checkFraming(result);
        if (!framing.ok) {
          if (t0 !== null) events.push("recalibrate");
          restartCalibration(framing.message);
          return view(events);
        }
        if (!(knee > STANDING_MIN_DEG)) {
          if (t0 !== null) events.push("recalibrate");
          restartCalibration("Stand up tall and stay still");
          return view(events);
        }
        const hips = hipMiddle(result.landmarks[0]);
        if (stillFrom && Math.hypot(hips.x - stillFrom.x, hips.y - stillFrom.y) > STILL_LIMIT) {
          events.push("recalibrate");
          restartCalibration("Stay still for a moment");
          return view(events);
        }
        stillFrom ??= hips;
        if (t0 === null) {
          t0 = t;
          capturedAt = clock().toISOString(); // when these frames began (calibration may have restarted)
        }
        record(result, t);
        calibration = Math.min(1, (t - t0) / CALIBRATION_MS);
        message = "Hold still…";
        tone = "good";
        if (t - t0 >= CALIBRATION_MS) {
          phase = "exercising";
          message = "Now begin";
          calibratedAt = at(t);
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
      const before = reps;
      reps = counter.current.update(knee, t - t0);
      if (reps > before) {
        events.push("rep");
        message = reps >= target ? `${reps}. That’s all ${target}. Well done!` : `${reps}`;
        tone = "good";
        const previous = repLog.at(-1)?.atMs ?? calibratedAt;
        repLog.push({ rep: reps, atMs: at(t), durationMs: at(t) - previous });
        note(t, message, tone);
      }
      if (reps >= target && targetAt === null) {
        targetAt = t;
        events.push("target");
      }
      if (targetAt !== null && t - targetAt >= FINISH_AFTER_TARGET_MS) phase = "done";
      return view(events);
    },

    pause() {
      paused = true;
      return view();
    },
    resume() {
      paused = false;
      lostSince = null;
      return view();
    },
    finish() {
      phase = "done";
      return view();
    },

    /**
     * What happened, as plain data (saved with the result, small enough to keep and show anywhere):
     * { version: 1, recordingId, calibrationMs, liveReps, reps: [{ rep, atMs, durationMs }],
     *   feedback: [{ atMs, text, tone }] }. Times are on the recording's clock; durationMs is since the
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
      };
    },

    /** The POST /api/sessions body. calibrationMs only when calibration finished. */
    payload(video, delegate) {
      return buildPayload({
        sessionId,
        exerciseId,
        cameraView: "front",
        capturedAt,
        calibrationMs: phase === "calibrating" ? null : CALIBRATION_MS,
        frames,
        video,
        delegate,
        timeSource,
        liveRepEstimate: reps,
      });
    },
  };
}
