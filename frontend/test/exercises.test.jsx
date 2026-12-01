// The exercise registry (exercises/*.json, shared with the backend) and the camera counters: every
// exercise loads with what screens need, and every exercise the camera counts has a counter.
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import Pictogram from "@/components/ui/Pictogram.jsx";
import { EXERCISES, demoFor, describeTarget, getExercise, inPosition } from "@/data/exercises.js";
import { COUNTERS } from "@/lib/pose/counters/index.js";
import { canTrackLive, createLiveSession } from "@/lib/session/liveSession.js";

const exerciseFiles = Object.entries(
  import.meta.glob(["../../exercises/*.json", "!../../exercises/*.schema.json"], { eager: true, import: "default" }),
);

describe("exercise registry", () => {
  it("loads every file, each named by its id", () => {
    expect(Object.keys(EXERCISES).sort()).toEqual(exerciseFiles.map(([, data]) => data.id).sort());
    for (const [path, data] of exerciseFiles) expect(path.split("/").at(-1)).toBe(`${data.id}.json`);
  });

  it("gives screens what each exercise file says", () => {
    expect(getExercise("sit_to_stand")).toMatchObject({
      name: "Sit to stand",
      kind: "reps",
      perSide: false,
      tracking: "live",
      pictogram: "sit_to_stand",
      defaultTarget: { reps: 10 },
    });
    expect(getExercise("arm_abduction")).toMatchObject({
      name: "Arm raises to the side",
      kind: "reps",
      perSide: true,
      tracking: "live",
    });
    expect(canTrackLive("arm_abduction", "standing")).toBe(true);
    expect(canTrackLive("arm_abduction", "seated")).toBe(false);
    expect(getExercise("shoulder_abduction").catalog).toBe(false);
    expect(getExercise("side_leg_raise")).toMatchObject({
      name: "Side leg raises",
      kind: "reps",
      perSide: true,
      tracking: "live",
    });
    expect(getExercise("shoulder_abduction")).toMatchObject({ kind: "reps", perSide: true, tracking: "live" });
    expect(describeTarget(getExercise("side_leg_raise"), { reps: 10 })).toBe("10 times each side");
    expect(describeTarget({ kind: "hold", perSide: true }, { seconds: 10 })).toBe("10 seconds each side");
    expect(getExercise("no_such_exercise")).toBeNull();
  });

  it("every exercise has what screens show", () => {
    for (const exercise of Object.values(EXERCISES)) {
      expect(exercise.name.length).toBeGreaterThan(0);
      expect(exercise.instructions.length).toBeGreaterThan(0);
      expect(["reps", "hold", "walk"]).toContain(exercise.kind);
      expect(["upper", "lower"]).toContain(exercise.bodyArea);
      const { container } = render(<Pictogram name={exercise.pictogram} />);
      expect(container.querySelector("svg")).not.toBeNull(); // its own drawing, or the plain figure
    }
  });
});

describe("how to do it", () => {
  it("words the instructions for the plan's position, or keeps the general ones", () => {
    const arms = getExercise("arm_abduction");
    expect(inPosition(arms, "seated").instructions).toMatch(/^Sit tall/);
    expect(inPosition(arms, "standing_with_support").instructions).toMatch(/holding a sturdy support/);
    expect(inPosition(arms, null)).toBe(arms);
    const legs = getExercise("side_leg_raise");
    expect(inPosition(legs, "standing_with_support")).toBe(legs); // the general wording is for this one
    expect(legs.instructions).toMatch(/walker with the brakes on/);
    expect(legs.instructions).not.toMatch(/back of a sturdy chair/);
  });

  it("picks the picture for the side, from the position or the default, with a still frame", () => {
    const legs = getExercise("side_leg_raise");
    expect(demoFor(legs, "standing", "left")).toEqual({
      src: "/exercises/side_leg_raise-left.gif",
      still: "/exercises/side_leg_raise-left.png",
      alt: expect.stringMatching(/your left leg/),
    });
    expect(demoFor(legs, "standing_with_support", "right").src).toBe("/exercises/side_leg_raise-right.gif");
    expect(demoFor(getExercise("sit_to_stand"), null, null).src).toBe("/exercises/sit_to_stand.gif");
    expect(demoFor(getExercise("shoulder_abduction"), "standing", "left")).toBeNull();
  });

  it("every picture describes itself, and sided pictures name their side", () => {
    for (const exercise of Object.values(EXERCISES).filter((e) => e.demo)) {
      for (const side of exercise.perSide ? ["left", "right"] : [null]) {
        const demo = demoFor(exercise, null, side);
        expect(demo.alt.length, exercise.id).toBeGreaterThan(20);
        if (side) expect(demo.alt, `${exercise.id} ${side}`).toContain(`your ${side}`);
      }
    }
  });
});

describe("camera counters", () => {
  it("every exercise the camera counts has a counter, and only those can start a live session", () => {
    for (const exercise of Object.values(EXERCISES)) {
      if (exercise.camera) {
        expect(COUNTERS[exercise.camera.counter], `lib/pose/counters/${exercise.camera.counter}.js`).toBeDefined();
        expect(canTrackLive(exercise.id)).toBe(true);
        expect(() => createLiveSession({ exerciseId: exercise.id, target: 10 })).not.toThrow();
      } else {
        expect(canTrackLive(exercise.id)).toBe(false);
        expect(() => createLiveSession({ exerciseId: exercise.id, target: 10 })).toThrow(/No live counter/);
      }
    }
  });

  it("every counter has the same shape", () => {
    for (const [name, counter] of Object.entries(COUNTERS)) {
      expect(counter.id).toBe(name);
      expect(typeof counter.startMessage).toBe("string");
      expect(typeof counter.notInStartMessage).toBe("string");
      expect(typeof counter.inStartPosition).toBe("function");
      const live = counter.create();
      expect(live.update(null, 0)).toBe(0); // nobody seen: nothing counted
      expect(live.atStart).toBe(false);
    }
  });
});
