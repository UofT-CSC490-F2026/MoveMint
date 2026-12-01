// lib/session/sessionFlow.js: an exercise session's steps, without rendering anything.
import { describe, expect, it } from "vitest";
import { findStop, initialSession, nextLabel, partLabel, resultOf, sessionReducer } from "@/lib/session/sessionFlow.js";

const exercise = { id: "sit_to_stand", kind: "reps" };
const twoSets = [
  { set: 1, side: null },
  { set: 2, side: null },
];
const context = (parts = twoSets, partIndex = 0) => ({ exercise, target: { reps: 10 }, parts, part: parts[partIndex] });
const run = (state, ...actions) => actions.reduce(sessionReducer, state);
const entry = (set, reps) => ({ set, side: null, reps, seconds: 0, startedAt: `t${set}a`, endedAt: `t${set}b` });
const finished = (set, reps, extra = {}) => ({
  type: "PART_FINISHED",
  entry: entry(set, reps),
  stoppedEarly: false,
  mode: "live",
  restNext: false,
  context: context(),
  now: "now",
  ...extra,
});

describe("starting", () => {
  it("starts on the safety check, or back on camera setup when the address says so", () => {
    expect(initialSession({ tracking: "live" })).toMatchObject({ step: "safety", mode: "live" });
    expect(initialSession({ tracking: "live", resumeCamera: true }).step).toBe("camera");
    expect(initialSession({ tracking: "manual", resumeCamera: true })).toMatchObject({
      step: "safety",
      mode: "manual",
    });
  });

  it("goes from the safety check to camera setup, or straight to tap-to-count", () => {
    expect(run(initialSession({ tracking: "live" }), { type: "SAFETY_PASSED" })).toMatchObject({
      step: "camera",
      safetyPassed: true,
    });
    expect(run(initialSession({ tracking: "manual" }), { type: "SAFETY_PASSED" }).step).toBe("exercise");
  });
});

describe("today's plan arriving", () => {
  it("no camera counter for this position: tap-to-count, back to whichever step they'd reached", () => {
    const onCamera = initialSession({ tracking: "live", resumeCamera: true });
    expect(run(onCamera, { type: "PLAN_LOADED", canTrackLive: false })).toMatchObject({
      mode: "manual",
      step: "safety",
    });
    const passed = run(initialSession({ tracking: "live" }), { type: "SAFETY_PASSED" });
    expect(run(passed, { type: "PLAN_LOADED", canTrackLive: false })).toMatchObject({
      mode: "manual",
      step: "exercise",
    });
  });

  it("not introduced in clinic yet: locked, before anything starts", () => {
    expect(
      run(initialSession({ tracking: "live" }), { type: "PLAN_LOADED", canTrackLive: true, locked: true }).step,
    ).toBe("locked");
    const counting = { ...initialSession({ tracking: "live" }), step: "countin" };
    expect(run(counting, { type: "PLAN_LOADED", canTrackLive: true, locked: true }).step).toBe("countin");
  });
});

describe("sets, rests and the summary", () => {
  const counting = run(initialSession({ tracking: "live" }), { type: "SAFETY_PASSED" }, { type: "CAMERA_READY" });

  it("goes set by set, resting between them and finding their spot again on camera", () => {
    let state = run(counting, finished(1, 8, { restNext: true }));
    expect(state).toMatchObject({ step: "rest", partIndex: 1 });
    state = run(state, { type: "REST_DONE" });
    expect(state.step).toBe("camera");
    state = run(state, { type: "CAMERA_READY" }, finished(2, 10));
    expect(state.step).toBe("summary");
    expect(state.done.map((d) => d.reps)).toEqual([8, 10]);
    expect(state.result).toMatchObject({
      exerciseId: "sit_to_stand",
      mode: "live",
      stoppedEarly: false,
      startedAt: "t1a",
      endedAt: "t2b",
      setsPlanned: 2,
    });
  });

  it("stopping early goes straight to the summary", () => {
    const state = run(counting, finished(1, 3, { stoppedEarly: true }));
    expect(state).toMatchObject({ step: "summary", result: { stoppedEarly: true } });
  });

  it("stopping during a rest saves what was done", () => {
    const resting = run(counting, finished(1, 8, { restNext: true }));
    const state = run(resting, { type: "STOPPED_DURING_REST", context: context(twoSets, 1), now: "now" });
    expect(state).toMatchObject({ step: "summary", result: { stoppedEarly: true } });
  });

  it("try again starts over from camera setup, not the safety check", () => {
    const state = run(counting, finished(1, 3, { stoppedEarly: true }), { type: "TRY_AGAIN" });
    expect(state).toMatchObject({ step: "camera", partIndex: 0, done: [], result: null });
  });

  it("switching to tap-to-count keeps going in manual mode", () => {
    expect(run(counting, { type: "SWITCHED_TO_MANUAL" })).toMatchObject({ step: "exercise", mode: "manual" });
  });
});

describe("feeling unwell and possible falls", () => {
  it("unwell: shows saving, then the answer", () => {
    const state = run(initialSession({ tracking: "live" }), { type: "UNWELL" });
    expect(state).toMatchObject({ step: "unwell", unwellAnswer: null });
    expect(run(state, { type: "UNWELL_SAVED", answer: { failed: true } }).unwellAnswer).toEqual({ failed: true });
  });

  it("a fall keeps its own report and answer, apart from the unwell one, and can be saved again", () => {
    const report = { kind: "suspected_fall" };
    let state = run(initialSession({ tracking: "live" }), { type: "FALL_DETECTED", report });
    expect(state).toMatchObject({ step: "fall", fall: { report, answer: null }, unwellAnswer: null });
    state = run(state, { type: "FALL_SAVED", answer: { failed: true } });
    expect(state.fall.answer).toEqual({ failed: true });
    state = run(state, { type: "FALL_SAVING" });
    expect(state.fall).toEqual({ report, answer: null });
  });

  it("an unknown action is a bug, not silently ignored", () => {
    expect(() => sessionReducer(initialSession({ tracking: "live" }), { type: "NOPE" })).toThrow(/NOPE/);
  });
});

describe("labels and helpers", () => {
  const sided = [
    { set: 1, side: "left" },
    { set: 1, side: "right" },
    { set: 2, side: "left" },
    { set: 2, side: "right" },
  ];

  it("names each part and what comes next", () => {
    expect(partLabel(sided, 1)).toBe("Set 1 of 2 · Right side");
    expect(nextLabel(sided, 0)).toBe("Next: right side");
    expect(nextLabel(sided, 1)).toBe("Next: set 2");
    expect(nextLabel(sided, 3)).toBe("Finish");
    expect(partLabel([{ set: 1, side: null }], 0)).toBe("");
  });

  it("finds the first stop for this exercise that isn't done", () => {
    const plan = [{ exerciseId: "a", status: "done" }, { exerciseId: "a", status: "next" }, { exerciseId: "b" }];
    expect(findStop(plan, "a")).toBe(1);
    expect(findStop([{ exerciseId: "a", status: "done" }], "a")).toBe(0);
    expect(findStop(plan, "zzz")).toBe(-1);
  });

  it("a result with nothing done still says which part it was", () => {
    const result = resultOf([], context(), "manual", true, "now");
    expect(result).toMatchObject({ stoppedEarly: true, startedAt: "now", endedAt: "now", mode: "manual" });
  });
});
