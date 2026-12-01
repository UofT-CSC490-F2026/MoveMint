import { describe, expect, it } from "vitest";
import { createLiveSession, canTrackLive } from "@/lib/session/liveSession.js";
import { getExercise } from "@/data/exercises.js";
import { pose } from "./poses.js";
import legCounter from "@/lib/pose/counters/side_leg_raise.js";
import armCounter from "@/lib/pose/counters/shoulder_abduction.js";

function raised(exercise, elevation = 0, side = "right") {
  const result = pose({ knee: 180 });
  const p = result.worldLandmarks[0];
  p[11] = { ...p[11], x: -0.18, y: -0.5 };
  p[12] = { ...p[12], x: 0.18, y: -0.5 };
  for (const [name, sign, shoulder, elbow, wrist, hip, knee, ankle] of [
    ["left", -1, 11, 13, 15, 23, 25, 27],
    ["right", 1, 12, 14, 16, 24, 26, 28],
  ]) {
    const a = name === side ? (elevation * Math.PI) / 180 : 0;
    const arm = exercise === "arm_abduction";
    const vector = [sign * Math.sin(a), Math.cos(a), 0];
    const put = (j, from, length, v) => {
      p[j] = { ...p[j], x: p[from].x + length * v[0], y: p[from].y + length * v[1], z: length * v[2] };
    };
    put(elbow, shoulder, 0.3, arm ? vector : [0, 1, 0]);
    put(wrist, elbow, 0.25, arm ? vector : [0, 1, 0]);
    put(knee, hip, 0.45, arm ? [0, 1, 0] : vector);
    put(ankle, knee, 0.45, arm ? [0, 1, 0] : vector);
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
      const view = session.frame(raised(exerciseId, peak * Math.sin((Math.PI * i) / 40), "left"), 3450 + i * 50);
      attempted ||= view.events.includes("attempt");
    }
    for (let t = 5500; t <= 6000; t += 50) {
      const view = session.frame(raised(exerciseId), t);
      attempted ||= view.events.includes("attempt");
    }
    expect(attempted).toBe(true);
    expect(session.view.reps).toBe(0);
    const payload = session.payload({ videoWidth: 1280, videoHeight: 720 }, "GPU");
    expect(payload).toMatchObject({ exercise_id: exerciseId, side: "left", camera_view: "front" });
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
    for (let i = 0; i <= 40; i++)
      session.frame(raised(exerciseId, peak * Math.sin((Math.PI * i) / 40), "right"), 3450 + i * 50);
    for (let t = 5500; t <= 6000; t += 50) session.frame(raised(exerciseId), t);
    expect(session.view.reps).toBe(0);
  });

  it("explains which side to lift instead of silently waiting on the opposite side", () => {
    const session = createLiveSession({ exerciseId, side: "left", target: 10 });
    session.startCalibration();
    for (let t = 0; t <= 3400; t += 50) session.frame(raised(exerciseId), t);
    let notice = null;
    for (let t = 3450; t <= 4700; t += 50) {
      const view = session.frame(raised(exerciseId, 40, "right"), t);
      if (view.events.includes("side")) notice = view.message;
    }
    expect(notice).toBe(`Lift your left ${exerciseId === "side_leg_raise" ? "leg" : "arm"} for this set.`);
    expect(session.view.reps).toBe(0);
    for (let t = 4750; t <= 5100; t += 50) session.frame(raised(exerciseId), t);
    expect(session.view.message).toBe("Keep going");
  });
});

it("keeps legacy arm IDs addressable while offering one arm exercise in the catalog", () => {
  expect(getExercise("arm_abduction").camera.counter).toBe("shoulder_abduction");
  expect(getExercise("shoulder_abduction").catalog).toBe(false);
  expect(canTrackLive("arm_abduction", "standing")).toBe(true);
  expect(canTrackLive("arm_abduction", "seated")).toBe(false);
});

function countLegFrames(samples) {
  const counter = legCounter.create("right");
  let count = 0;
  for (const [t, elevation, visible = true] of samples) {
    const world = raised("side_leg_raise", elevation).worldLandmarks[0];
    if (!visible) world[26].visibility = 0.1;
    count = counter.update(world, t);
  }
  return count;
}

function legCycle(peak = 35) {
  return [
    ...Array.from({ length: 10 }, (_, i) => [i * 50, 0]),
    ...Array.from({ length: 41 }, (_, i) => [500 + i * 50, peak * Math.sin((Math.PI * i) / 40)]),
    ...Array.from({ length: 10 }, (_, i) => [2550 + i * 50, 0]),
  ];
}

it("submits a shallow side-leg attempt so the server can coach its range", () => {
  expect(countLegFrames(legCycle(8))).toBe(1);
});

it("does not turn a single tracking spike into a side-leg attempt", () => {
  const samples = legCycle(0);
  samples[20][1] = 35;
  expect(countLegFrames(samples)).toBe(0);
});

it("keeps a side-leg attempt through a brief tracking dropout, but rejects long gaps", () => {
  const samples = legCycle();
  samples[25][2] = false;
  expect(countLegFrames(samples)).toBe(1);
  expect(countLegFrames(samples.filter(([t]) => t < 1000 || t > 1500))).toBe(0);
});

it("uses the standing calibration rather than a noisy final frame as the neutral pose", () => {
  const session = createLiveSession({ exerciseId: "side_leg_raise", side: "right", target: 10 });
  session.startCalibration();
  for (let t = 0; t < 3000; t += 50) session.frame(raised("side_leg_raise"), t);
  session.frame(raised("side_leg_raise", 10), 3000);
  for (const [t, elevation] of legCycle()) session.frame(raised("side_leg_raise", elevation), 3050 + t);
  expect(session.view.reps).toBe(1);
});

it("counts consecutive side-leg raises without requiring an extra pause between reps", () => {
  const samples = Array.from({ length: 10 }, (_, i) => [i * 50, 0]);
  for (let rep = 0; rep < 3; rep++) {
    for (let i = 0; i < 40; i++) samples.push([500 + rep * 2000 + i * 50, 35 * Math.sin((Math.PI * i) / 40)]);
  }
  for (let t = 6500; t <= 7000; t += 50) samples.push([t, 0]);
  expect(countLegFrames(samples)).toBe(3);
});

it.each([6, 7, 8])("counts one raise once when standing still at a %s-degree tracking offset", (offset) => {
  const samples = legCycle().filter(([t]) => t < 2500);
  for (let t = 2500; t <= 15000; t += 50) samples.push([t, offset]);
  expect(countLegFrames(samples)).toBe(1);
});

it("baseline recording does not count up to its target after a single lift", () => {
  const session = createLiveSession({ exerciseId: "side_leg_raise", target: 3 });
  session.startCalibration();
  for (let t = 0; t <= 3400; t += 50) session.frame(raised("side_leg_raise"), t);
  const samples = legCycle().filter(([t]) => t < 2500);
  for (let t = 2500; t <= 15000; t += 50) samples.push([t, 7]);
  for (const [t, elevation] of samples) session.frame(raised("side_leg_raise", elevation), 3450 + t);
  expect(session.view.reps).toBe(1);
  expect(session.view.phase).toBe("exercising");
});

it("counts a fresh lift after an offset return, without counting idle tracking jitter", () => {
  const samples = legCycle().filter(([t]) => t < 2500);
  for (let t = 2500; t < 8000; t += 50) samples.push([t, 7 + 1.5 * Math.sin(t / 300)]);
  expect(countLegFrames(samples)).toBe(1);
  for (let i = 0; i <= 40; i++) samples.push([8000 + i * 50, 7 + 28 * Math.sin((Math.PI * i) / 40)]);
  for (let t = 10050; t <= 12000; t += 50) samples.push([t, 7]);
  expect(countLegFrames(samples)).toBe(2);
});

it("keeps the baseline count at its target during the automatic finish delay", () => {
  const session = createLiveSession({ exerciseId: "side_leg_raise", target: 1 });
  session.startCalibration();
  for (let t = 0; t <= 3400; t += 50) session.frame(raised("side_leg_raise"), t);
  for (let rep = 0; rep < 2; rep++) {
    for (const [t, elevation] of legCycle()) session.frame(raised("side_leg_raise", elevation), 3450 + rep * 3000 + t);
  }
  expect(session.view.reps).toBe(1);
  expect(session.summary().reps).toHaveLength(1);
});

describe.each(["arm_abduction", "side_leg_raise"])("%s responsive detection", (exerciseId) => {
  const peak = exerciseId === "arm_abduction" ? 90 : 45;
  function feed(samples, change = () => {}) {
    const counter = (exerciseId === "arm_abduction" ? armCounter : legCounter).create("left");
    let count = 0;
    for (const [t, elevation] of samples) {
      const world = raised(exerciseId, elevation, "left").worldLandmarks[0];
      change(world, t);
      count = counter.update(world, t);
    }
    return count;
  }
  const cycle = (offset = 0) => [
    ...Array.from({ length: 10 }, (_, i) => [i * 50, 0]),
    ...Array.from({ length: 41 }, (_, i) => [500 + i * 50, Math.max(offset, peak * Math.sin((Math.PI * i) / 40))]),
    ...Array.from({ length: 80 }, (_, i) => [2550 + i * 50, offset]),
  ];

  it("recognizes the return with a modest standing offset and stays at one while idle", () => {
    expect(feed(cycle(exerciseId === "arm_abduction" ? 18 : 10))).toBe(1);
  });

  it("detects movement through an occluded wrist or ankle, leaving form assessment to the server", () => {
    expect(
      feed(cycle(), (world, t) => {
        if (t >= 1000 && t <= 1450) world[exerciseId === "arm_abduction" ? 15 : 27].visibility = 0.1;
      }),
    ).toBe(1);
  });

  it("keeps a lift through a 350 ms frame gap", () => {
    expect(feed(cycle().filter(([t]) => t < 1100 || t > 1350))).toBe(1);
  });

  it("recognizes three continuous cycles without requiring a pause at the bottom", () => {
    const samples = Array.from({ length: 10 }, (_, i) => [i * 50, 0]);
    for (let rep = 0; rep < 3; rep++) {
      for (let i = 0; i < 40; i++) samples.push([500 + rep * 2000 + i * 50, peak * Math.sin((Math.PI * i) / 40)]);
    }
    for (let t = 6500; t <= 7000; t += 50) samples.push([t, 0]);
    expect(feed(samples)).toBe(3);
  });
});
