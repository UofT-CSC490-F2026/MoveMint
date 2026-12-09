// The live session engine (lib/session/liveSession.js), fed made-up poses frame by frame at 30 fps.
import { describe, expect, it } from "vitest";
import {
  CALIBRATION_MS,
  FINISH_AFTER_TARGET_MS,
  LOST_AFTER_MS,
  MIDDLE_MESSAGE,
  createLiveSession,
} from "@/lib/session/liveSession.js";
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
  const session = createLiveSession({
    exerciseId: "sit_to_stand",
    target,
    clock: () => new Date("2026-11-25T15:00:00Z"),
  });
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
  it("prioritizes the stop-hand prompt over framing and requires a fresh stillness check after hands lower", () => {
    const session = createLiveSession({ exerciseId: "sit_to_stand", target: 2 });
    session.startCalibration();
    const standing = run(session, { from: 0, ms: 1800, make: () => pose() });
    expect(standing.view.calibration).toBeGreaterThan(0.5);
    const hands = run(session, { from: standing.t, ms: 900, make: () => pose({ hands: true, size: 1.6 }) });
    expect(hands.view.message).toBe("Keep both hands up to stop");
    expect(hands.view.calibration).toBe(0);
    expect(session.frameCount).toBe(0);
    const lowered = run(session, { from: hands.t, ms: 1500, make: () => pose() });
    expect(lowered.view.phase).toBe("calibrating");
    expect(lowered.view.message).not.toBe("Keep going");
    const finished = run(session, { from: lowered.t, ms: 1900, make: () => pose() }); // includes the 250 ms hand-tracking grace period
    expect(finished.view.phase).toBe("exercising");
  });

  it("retries unstable world-depth tracking before starting, even when the image stays still", () => {
    const session = createLiveSession({ exerciseId: "side_leg_raise", target: 3 });
    session.startCalibration();
    const unstable = run(session, {
      from: 0,
      ms: CALIBRATION_MS + 1,
      make: (t) => {
        const result = pose({ knee: 180 });
        for (const j of [11, 12, 27, 28]) result.worldLandmarks[0][j].z = Math.floor(t / FRAME) % 2 ? 0.08 : -0.08;
        return result;
      },
    });
    expect(unstable.events).toContain("recalibrate");
    expect(session.view.phase).toBe("calibrating");
    expect(session.view.message).toBe("Hold still while the camera settles");
    expect(session.frameCount).toBe(0);
    const stable = run(session, { from: unstable.t, ms: 3100, make: () => pose({ knee: 180 }) });
    expect(stable.events).toContain("calibrated");
    expect(session.view.phase).toBe("exercising");
  });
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

  it("starts again while they are still walking in, even straight toward the camera", () => {
    const session = createLiveSession({ exerciseId: "sit_to_stand", target: 3 });
    session.startCalibration();
    const { events, view } = run(session, { from: 0, ms: 2500, make: (t) => pose({ size: 0.8 + t / 10000 }) });
    expect(events).toContain("recalibrate");
    expect(view.phase).toBe("calibrating");
  });

  it("refuses an exercise with no live counter", () => {
    expect(() => createLiveSession({ exerciseId: "unsupported_exercise", target: 10 })).toThrow(/No live counter/);
  });
});

describe("form-gated counting", () => {
  const verdict = (index, correct, extra = {}) => ({
    rep_index: index,
    end_ms: 4000 + index * 1500,
    assessment: { status: "assessed", predicted_correct: correct, needs_review: !correct, ...extra },
  });
  function checkedSession() {
    const session = createLiveSession({ exerciseId: "sit_to_stand", target: 1, requireAssessment: true });
    session.startCalibration();
    const { t } = run(session, { from: 0, ms: CALIBRATION_MS + 100, make: () => pose() });
    return { session, t };
  }

  it("learns three reference reps once, then counts the next assessed rep", () => {
    const { session } = checkedSession();
    for (let index = 0; index < 3; index += 1) {
      const reference = verdict(index, true, { status: "calibration_reference" });
      session.assessAttempt(reference);
      session.assessAttempt(reference);
      expect(session.view.baselineReps).toBe(index + 1);
      expect(session.view.reps).toBe(0);
    }
    expect(session.view.message).toContain("Baseline ready");
    expect(session.assessAttempt(verdict(3, true)).reps).toBe(1);
  });

  it("waits for heuristic review without recording an incorrect attempt, then counts its pass once", () => {
    const { session } = checkedSession();
    const pending = verdict(0, false, { heuristic_review_required: true, heuristic_review_status: "pending" });
    const waiting = session.assessAttempt(pending);
    expect(waiting.events).not.toContain("form_incorrect");
    expect(waiting.reps).toBe(0);
    const resolved = verdict(0, true, { heuristic_review_required: true, heuristic_review_status: "complete" });
    expect(session.assessAttempt(resolved).reps).toBe(1);
    expect(session.assessAttempt(resolved).reps).toBe(1);
  });

  it("keeps a heuristic-confirmed error uncounted after a gate referral", () => {
    const { session } = checkedSession();
    const result = session.assessAttempt(
      verdict(0, false, { heuristic_review_required: true, heuristic_review_status: "complete" }),
    );
    expect(result.reps).toBe(0);
    expect(result.events).toContain("form_incorrect");
  });

  it("counts an explicitly accommodated attempt once while retaining ordinary failure gating", () => {
    const { session } = checkedSession();
    expect(session.assessAttempt(verdict(0, false)).reps).toBe(0);
    const accommodated = verdict(1, false, { accepted_with_accommodation: true });
    expect(session.assessAttempt(accommodated).reps).toBe(1);
    expect(session.assessAttempt(accommodated).reps).toBe(1);
  });

  it("does not count or finish before assessment, holds on failure, and recovers only on a new success", () => {
    const { session, t } = checkedSession();
    const attempt = rep(session, t);
    expect(attempt.events).toContain("attempt");
    expect(attempt.events).not.toContain("rep");
    expect(session.view.reps).toBe(0);
    expect(session.view.tone).toBe("adjust");
    expect(session.assessAttempt(verdict(0, false)).formState).toBe("incorrect");
    session.pause();
    session.resume();
    const retry = rep(session, attempt.t);
    expect(session.view.reps).toBe(0);
    expect(session.view.formState).toBe("incorrect");
    expect(session.view.message).toContain("Count paused");
    const waiting = run(session, { from: retry.t, ms: 5000, make: () => pose() });
    expect(waiting.view.phase).toBe("exercising");
    session.assessAttempt(verdict(0, true)); // revised/duplicate old results cannot clear the hold
    expect(session.view.reps).toBe(0);
    const passed = session.assessAttempt(verdict(1, true));
    expect(passed.reps).toBe(1);
    expect(passed.formState).toBe("correct");
    expect(passed.events).toContain("rep");
    session.assessAttempt(verdict(1, true));
    expect(session.view.reps).toBe(1);
    const done = run(session, { from: waiting.t, ms: FINISH_AFTER_TARGET_MS + 100, make: () => pose() });
    expect(done.view.phase).toBe("done");
    expect(session.summary().liveReps).toBe(1);
    expect(session.summary().reps).toHaveLength(1);
  });

  it("keeps only the attempts that weren't counted, each with the cue spoken for it", () => {
    const { session } = checkedSession();
    session.noteAttempt(verdict(0, false));
    session.noteAttempt(verdict(0, false)); // later snapshots repeat past reps
    session.noteAttempt(verdict(1, true));
    session.noteAttempt({ rep_index: 2, end_ms: 9000, assessment: { status: "calibration_reference" } });
    expect(session.noteCoaching({ repIndex: 1, text: "Nice and steady." })).toBe(false); // a counted rep
    expect(session.noteCoaching({ repIndex: 0, text: "Try standing a little taller.", heuristic: "extension" })).toBe(
      true,
    );
    expect(session.summary().incomplete).toEqual([
      { repIndex: 0, atMs: 4000, cue: "Try standing a little taller.", issue: "extension" },
    ]);
  });

  it("never treats references, unreliable tracking, unavailable services or review flags as success", () => {
    const { session } = checkedSession();
    session.formUnavailable("assessment_timeout");
    expect(session.view.message).toContain("taking too long");
    expect(session.view.reps).toBe(0);
    for (const status of ["calibration_reference", "awaiting_reference", "insufficient_data", "unavailable"]) {
      session.assessAttempt({ rep_index: status, assessment: { status } });
      expect(session.view.reps).toBe(0);
      expect(session.view.tone).toBe("adjust");
    }
    session.assessAttempt(verdict(0, true, { needs_review: true }));
    expect(session.view.formState).toBe("incorrect");
    session.formUnavailable();
    expect(session.view.formState).toBe("incorrect");
    expect(session.view.reps).toBe(0);
    session.assessAttempt(verdict(1, true));
    expect(session.view.reps).toBe(1);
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

describe("drifting to one side", () => {
  const count = (events, name) => events.filter((event) => event === name).length;

  it("reminds them to step back to the middle while standing, at most every 8 s, and keeps counting", () => {
    const { session, t } = calibrated(10);
    const brief = run(session, { from: t, ms: 1500, make: () => pose({ hipX: 0.85 }) });
    expect(brief.events).not.toContain("middle"); // a moment off to one side is fine
    const off = run(session, { from: brief.t, ms: 1000, make: () => pose({ hipX: 0.85 }) });
    expect(count(off.events, "middle")).toBe(1);
    expect(off.view).toMatchObject({ message: MIDDLE_MESSAGE, tone: "adjust" });
    const stays = run(session, { from: off.t, ms: 6000, make: () => pose({ hipX: 0.85 }) });
    expect(stays.events).not.toContain("middle");
    const sat = run(session, { from: stays.t, ms: 400, make: () => pose({ knee: 90, hipX: 0.85 }) });
    const counted = run(session, { from: sat.t, ms: 400, make: () => pose({ hipX: 0.85 }) });
    expect(counted.view.reps).toBe(1); // still counted off to one side
    const back = run(session, { from: counted.t, ms: 300, make: () => pose() });
    expect(back.view).toMatchObject({ message: "Keep going", tone: "good" });
  });

  it("ignores sitting off to one side, and the wider band near the middle", () => {
    const { session, t } = calibrated(10);
    const seated = run(session, { from: t, ms: 4000, make: () => pose({ knee: 90, hipX: 0.85 }) });
    const near = run(session, { from: seated.t, ms: 4000, make: () => pose({ hipX: 0.7 }) });
    expect([...seated.events, ...near.events]).not.toContain("middle");
  });
});

describe("walking", () => {
  it("doesn't count bending knees while walking up to the laptop", () => {
    const { session, t } = calibrated();
    const near = run(session, { from: t, ms: 400, make: () => pose({ knee: 90, size: 1.2 }) });
    const at = run(session, { from: near.t, ms: 400, make: () => pose({ knee: 170, size: 1.6 }) });
    expect(at.view.reps).toBe(0);
    expect(at.events).toEqual(["moved"]);
    expect(at.view).toMatchObject({ message: "Go back to your spot, so I can count", tone: "adjust" });
    const again = run(session, { from: at.t, ms: 400, make: () => pose({ knee: 90, size: 1.6 }) });
    expect(run(session, { from: again.t, ms: 400, make: () => pose({ size: 1.6 }) }).view.reps).toBe(0); // still at the laptop
  });

  it("doesn't count walking across, and counts again back at the spot", () => {
    const { session, t } = calibrated();
    const away = run(session, { from: t, ms: 400, make: () => pose({ knee: 90, hipX: 0.4 }) });
    const there = run(session, { from: away.t, ms: 400, make: () => pose({ hipX: 0.25 }) });
    expect(there.events).toEqual(["moved"]);
    const back = run(session, { from: there.t, ms: 400, make: () => pose() });
    const one = rep(session, back.t);
    expect(one.view.reps).toBe(1);
    expect(session.summary().reps).toHaveLength(1);
  });

  it("counts a rep that ends leaning back, when the feet stayed planted", () => {
    const { session, t } = calibrated();
    const down = run(session, { from: t, ms: 400, make: () => pose({ knee: 90 }) });
    // Leaning back makes the torso look shorter from the front; the feet don't move.
    const leanBack = () => {
      const result = pose();
      for (const i of [0, 11, 12])
        result.landmarks[0][i] = { ...result.landmarks[0][i], y: result.landmarks[0][i].y + 0.12 };
      return result;
    };
    expect(run(session, { from: down.t, ms: 400, make: leanBack }).view.reps).toBe(1);
  });

  it("still counts a rep that leans, looks smaller while seated, or shifts a little", () => {
    const { session, t } = calibrated();
    const down = run(session, { from: t, ms: 400, make: () => pose({ knee: 90, hipY: 0.6, hipX: 0.52, size: 0.8 }) });
    expect(run(session, { from: down.t, ms: 400, make: () => pose({ hipX: 0.52 }) }).view.reps).toBe(1);
  });
});

describe("raised hands", () => {
  it("both held above the head stop the session and leave the gesture out of the recording", () => {
    const { session, t } = calibrated();
    const one = rep(session, t);
    const before = session.frameCount;
    const up = run(session, { from: one.t, ms: 2000, make: () => pose({ hands: true }) });
    expect(up.events).toEqual(["hand"]);
    expect(up.view).toMatchObject({ phase: "done", handStopped: true, reps: 1 });
    expect(session.frameCount).toBe(before);
    expect(session.payload({ videoWidth: 1, videoHeight: 1 }, "CPU").client.live_rep_estimate).toBe(1);
  });

  it("lowering either hand carries on; holding both hands also stops during calibration", () => {
    const { session, t } = calibrated();
    const up = run(session, { from: t, ms: 800, make: () => pose({ hands: true }) });
    expect(up.view).toMatchObject({ phase: "exercising", message: "Keep both hands up to stop" });
    const down = run(session, { from: up.t, ms: 600, make: () => pose({ hand: true }) });
    expect(down.events).toEqual(["handdown"]);
    expect(rep(session, down.t).view.reps).toBe(1);

    const other = createLiveSession({ exerciseId: "sit_to_stand", target: 3 });
    other.startCalibration();
    expect(run(other, { from: 0, ms: 2500, make: () => pose({ hands: true }) }).view).toMatchObject({
      phase: "done",
      handStopped: true,
    });
  });

  it("starts again after a pause", () => {
    const { session, t } = calibrated();
    const up = run(session, { from: t, ms: 1000, make: () => pose({ hands: true }) });
    session.pause();
    session.resume();
    expect(run(session, { from: up.t, ms: 1000, make: () => pose({ hands: true }) }).view.phase).toBe("exercising");
  });

  it("one raised hand does not start the stop timer or interrupt counting", () => {
    const { session, t } = calibrated();
    const up = run(session, { from: t, ms: 2500, make: () => pose({ hand: true }) });
    expect(up.events).not.toContain("hand");
    expect(up.view).toMatchObject({ phase: "exercising", handStopped: false });
    expect(rep(session, up.t).view.reps).toBe(1);
    const both = run(session, { from: up.t + 1000, ms: 800, make: () => pose({ hands: true }) });
    expect(both.view.phase).toBe("exercising");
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
      "Now begin",
      "1",
      "I can’t see you. Step back into view.",
      "I can see you again",
      "2. That’s all 2. Well done!",
    ]);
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
      payload_version: "1",
      exercise_id: "sit_to_stand",
      participant_id: "patient",
      camera_view: "front",
      captured_at: "2026-11-25T15:00:00.000Z",
      calibration: { start_ms: 0, end_ms: 3000 },
      client: {
        delegate: "GPU",
        time_source: "performance.now",
        video_width: 1280,
        video_height: 720,
        live_rep_estimate: 1,
      },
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
