// The live session engine (lib/liveSession.js), fed made-up poses frame by frame at 30 fps.
import { describe, expect, it } from "vitest";
import { CALIBRATION_MS, FINISH_AFTER_TARGET_MS, LOST_AFTER_MS, createLiveSession } from "../src/lib/liveSession.js";
import { pose, nobody } from "./poses.js";

const FRAME = 1000 / 30;

function run(session, { from, ms, make }) {
  let view = session.view;
  const events = [];
  let t = from;
  for (; t < from + ms; t += FRAME) {
    view = session.frame(make(t), t, {});
    events.push(...view.events);
  }
  return { view, events, t };
}

function calibrated(target = 3) {
  const session = createLiveSession({ exerciseId: "sit_to_stand", target, clock: () => new Date("2026-11-25T15:00:00Z") });
  session.startCalibration();
  const { t } = run(session, { from: 0, ms: CALIBRATION_MS + 100, make: () => pose() });
  return { session, t };
}

/** One sit-to-stand: seated `ms` then standing `ms`. */
function rep(session, from, ms = 400) {
  const a = run(session, { from, ms, make: () => pose({ knee: 90 }) });
  const b = run(session, { from: a.t, ms, make: () => pose({ knee: 170 }) });
  return { view: b.view, events: [...a.events, ...b.events], t: b.t };
}

describe("calibration", () => {
  it("completes after 3 s standing still, then counting starts", () => {
    const session = createLiveSession({ exerciseId: "sit_to_stand", target: 3 });
    session.startCalibration();
    const half = run(session, { from: 0, ms: 1500, make: () => pose() });
    expect(half.view.phase).toBe("calibrating");
    expect(half.view.calibration).toBeGreaterThan(0.4);
    const rest = run(session, { from: half.t, ms: 1600, make: () => pose() });
    expect(rest.events).toContain("calibrated");
    expect(rest.view.phase).toBe("exercising");
    expect(rest.view.message).toBe("Now begin");
  });

  it("starts again if they move, sit, or leave the frame", () => {
    for (const [make, message] of [
      [(t) => pose({ hipX: 0.45 + (t > 1000 ? 0.1 : 0) }), "Stay still for a moment"],
      [(t) => pose({ knee: t > 1000 ? 100 : 170 }), "Stand up tall and stay still"],
      [(t) => (t > 1000 ? nobody() : pose()), "Step in front of the camera"],
    ]) {
      const session = createLiveSession({ exerciseId: "sit_to_stand", target: 3 });
      session.startCalibration();
      let restart = null;
      for (let t = 0; t < 1100 && !restart; t += FRAME) {
        const view = session.frame(make(t), t, {});
        if (view.events.includes("recalibrate")) restart = { view, frames: session.frameCount };
      }
      expect(restart.view.phase).toBe("calibrating");
      expect(restart.view.message).toBe(message);
      expect(restart.view.calibration).toBe(0);
      expect(restart.frames).toBe(0); // the recording starts again too
    }
  });

  it("refuses an exercise with no live counter", () => {
    expect(() => createLiveSession({ exerciseId: "calf_raise", target: 10 })).toThrow(/No live counter/);
  });
});

describe("counting", () => {
  it("counts each stand-up, reaches the target, then finishes by itself", () => {
    const { session, t } = calibrated(2);
    const one = rep(session, t);
    expect(one.events).toContain("rep");
    expect(one.view.reps).toBe(1);
    expect(one.view.message).toBe("1");
    const two = rep(session, one.t);
    expect(two.view.reps).toBe(2);
    expect(two.events).toContain("target");
    expect(two.view.message).toBe("2. That’s all 2. Well done!");
    expect(two.view.phase).toBe("exercising");
    const after = run(session, { from: two.t, ms: FINISH_AFTER_TARGET_MS + 100, make: () => pose() });
    expect(after.view.phase).toBe("done");
  });

  it("says when it can't see them, doesn't count meanwhile, and says when they're back", () => {
    const { session, t } = calibrated();
    const gone = run(session, { from: t, ms: LOST_AFTER_MS + 100, make: () => nobody() });
    expect(gone.events).toEqual(["lost"]);
    expect(gone.view.lost).toBe(true);
    expect(gone.view.message).toBe("I can’t see you. Step back into view.");
    const back = run(session, { from: gone.t, ms: 100, make: () => pose() });
    expect(back.events).toContain("found");
    expect(back.view.lost).toBe(false);
    expect(back.view.reps).toBe(0);
  });

  it("a short blip of no person is not 'lost'", () => {
    const { session, t } = calibrated();
    expect(run(session, { from: t, ms: 500, make: () => nobody() }).events).toEqual([]);
  });

  it("paused frames are neither recorded nor counted", () => {
    const { session, t } = calibrated();
    const before = session.frameCount;
    session.pause();
    const during = rep(session, t);
    expect(during.view.reps).toBe(0);
    expect(session.frameCount).toBe(before);
    session.resume();
    expect(rep(session, during.t).view.reps).toBe(1);
  });
});

describe("session summary", () => {
  it("logs each rep and each message on the recording's clock, without calibration", () => {
    const { session, t } = calibrated(2);
    const one = rep(session, t);
    const gone = run(session, { from: one.t, ms: LOST_AFTER_MS + 100, make: () => nobody() });
    const back = run(session, { from: gone.t, ms: 100, make: () => pose() });
    rep(session, back.t);
    const summary = session.summary();
    expect(summary).toMatchObject({ version: 1, calibrationMs: 3000, liveReps: 2 });
    expect(summary.recordingId).toBe(session.payload({ videoWidth: 1, videoHeight: 1 }, "CPU").session_id);
    expect(summary.reps.map((r) => r.rep)).toEqual([1, 2]);
    const [first, second] = summary.reps;
    expect(first.atMs).toBeGreaterThan(3000);
    expect(first.durationMs).toBe(first.atMs - 3000); // the first is timed from when counting started
    expect(second.durationMs).toBe(second.atMs - first.atMs);
    expect(summary.feedback.map((f) => f.text)).toEqual([
      "Now begin", "1", "I can’t see you. Step back into view.", "I can see you again", "2. That’s all 2. Well done!"]);
    expect(summary.feedback.map((f) => f.tone)).toEqual(["good", "good", "adjust", "good", "good"]);
    const times = summary.feedback.map((f) => f.atMs);
    expect(times).toEqual([...times].sort((a, b) => a - b));
  });

  it("stopped during calibration: nothing counted, nothing logged", () => {
    const session = createLiveSession({ exerciseId: "sit_to_stand", target: 3 });
    session.startCalibration();
    run(session, { from: 0, ms: 1000, make: () => pose() });
    expect(session.summary()).toMatchObject({ calibrationMs: null, liveReps: 0, reps: [], feedback: [] });
  });
});

describe("recording", () => {
  it("builds the payload_version 1 body the pipeline expects", () => {
    const { session, t } = calibrated(3);
    rep(session, t);
    const video = { videoWidth: 1280, videoHeight: 720 };
    const payload = session.payload(video, "GPU");
    expect(payload).toMatchObject({
      payload_version: "1", exercise_id: "sit_to_stand", participant_id: "patient", camera_view: "front",
      captured_at: "2026-11-25T15:00:00.000Z", calibration: { start_ms: 0, end_ms: 3000 },
      client: { delegate: "GPU", time_source: "performance.now", video_width: 1280, video_height: 720, live_rep_estimate: 1 },
    });
    expect(payload.session_id).toMatch(/^[0-9a-f-]{36}$/);
    expect(payload.frames[0].t_ms).toBe(0);
    expect(payload.frames[0].world).toHaveLength(33);
    expect(payload.frames[0].world[0]).toHaveLength(5);
    const times = payload.frames.map((f) => f.t_ms);
    expect(times).toEqual([...times].sort((a, b) => a - b));
  });

  it("uses the camera's capture clock when the browser gives one", () => {
    const session = createLiveSession({ exerciseId: "sit_to_stand", target: 3 });
    session.startCalibration();
    session.frame(pose(), 5, { captureTime: 1000 });
    session.frame(pose(), 40, { captureTime: 1033.3 });
    const payload = session.payload({ videoWidth: 1, videoHeight: 1 }, "CPU");
    expect(payload.client.time_source).toBe("captureTime");
    expect(payload.frames.map((f) => f.t_ms)).toEqual([0, 33.3]);
    expect(payload.calibration).toBeNull(); // calibration didn't finish
  });
});
