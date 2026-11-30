import { describe, expect, it } from "vitest";
import { createLiveSession, canTrackLive } from "../src/lib/liveSession.js";
import { getExercise } from "../src/data/exercises.js";
import { pose } from "./poses.js";

function raised(exercise, elevation = 0, side = "right") {
  const result = pose({ knee: 180 });
  const p = result.worldLandmarks[0];
  p[11] = { ...p[11], x: -.18, y: -.5 };
  p[12] = { ...p[12], x: .18, y: -.5 };
  for (const [name, sign, shoulder, elbow, wrist, hip, knee, ankle] of [
    ["left", -1, 11, 13, 15, 23, 25, 27], ["right", 1, 12, 14, 16, 24, 26, 28],
  ]) {
    const a = name === side ? elevation * Math.PI / 180 : 0;
    const arm = exercise === "arm_abduction";
    const vector = [sign * Math.sin(a), Math.cos(a), 0];
    const put = (j, from, length, v) => {
      p[j] = { ...p[j], x: p[from].x + length * v[0], y: p[from].y + length * v[1], z: length * v[2] };
    };
    put(elbow, shoulder, .3, arm ? vector : [0, 1, 0]);
    put(wrist, elbow, .25, arm ? vector : [0, 1, 0]);
    put(knee, hip, .45, arm ? [0, 1, 0] : vector);
    put(ankle, knee, .45, arm ? [0, 1, 0] : vector);
  }
  return result;
}

describe.each(["arm_abduction", "side_leg_raise"])("%s camera integration", (exerciseId) => {
  it("calibrates locally, sends an attempt with landmarks, and waits for backend acceptance", () => {
    const session = createLiveSession({ exerciseId, side: "left", target: 10, requireAssessment: true });
    session.startCalibration();
    for (let t = 0; t <= 3400; t += 50) session.frame(raised(exerciseId), t);
    expect(session.view.phase).toBe("exercising");
    let attempted = false;
    const peak = exerciseId === "arm_abduction" ? 90 : 35;
    for (let i = 0; i <= 40; i++) {
      const view = session.frame(raised(exerciseId, peak * Math.sin(Math.PI * i / 40), "left"), 3450 + i * 50);
      attempted ||= view.events.includes("attempt");
    }
    for (let t = 5500; t <= 6000; t += 50) {
      const view = session.frame(raised(exerciseId), t);
      attempted ||= view.events.includes("attempt");
    }
    expect(attempted).toBe(true);
    expect(session.view.reps).toBe(0);
    const payload = session.payload({ videoWidth: 1280, videoHeight: 720 }, "GPU");
    expect(payload).toMatchObject({ exercise_id: exerciseId, side: "left", camera_view: "oblique" });
    expect(payload.frames[0].world).toHaveLength(33);
    expect(payload).not.toHaveProperty("video");
    session.assessAttempt({ rep_index: 0, end_ms: 5900, assessment: { status: "assessed", predicted_correct: true } });
    expect(session.view.reps).toBe(1);
    session.assessAttempt({ rep_index: 0, end_ms: 5900, assessment: { status: "assessed", predicted_correct: true } });
    expect(session.view.reps).toBe(1);
  });

  it("does not count the opposite limb for a prescribed side", () => {
    const session = createLiveSession({ exerciseId, side: "left", target: 10 });
    session.startCalibration();
    for (let t = 0; t <= 3400; t += 50) session.frame(raised(exerciseId), t);
    const peak = exerciseId === "arm_abduction" ? 90 : 35;
    for (let i = 0; i <= 40; i++) session.frame(raised(exerciseId, peak * Math.sin(Math.PI * i / 40), "right"), 3450 + i * 50);
    for (let t = 5500; t <= 6000; t += 50) session.frame(raised(exerciseId), t);
    expect(session.view.reps).toBe(0);
  });
});

it("keeps legacy arm IDs addressable while offering one arm exercise in the catalog", () => {
  expect(getExercise("arm_abduction").camera.counter).toBe("shoulder_abduction");
  expect(getExercise("shoulder_abduction").catalog).toBe(false);
  expect(canTrackLive("arm_abduction", "standing")).toBe(true);
  expect(canTrackLive("arm_abduction", "seated")).toBe(false);
});
