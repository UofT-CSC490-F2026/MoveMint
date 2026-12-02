import { expect, it } from "vitest";
import { beginLine, getReadyLine, sessionLines, BEGIN, getReadyText } from "@/lib/speech/spokenLines.js";
import { getExercise } from "@/data/exercises.js";

it.each(["arm_abduction", "shoulder_abduction", "side_leg_raise"])(
  "preloads both sides of %s before the camera session",
  (id) => {
    const exercise = getExercise(id);
    const lines = sessionLines(exercise, { reps: 3 }, { live: true, sides: ["left", "right"] });
    for (const side of ["left", "right"]) {
      expect(lines).toContain(getReadyLine(exercise, side));
      expect(lines).toContain(beginLine(exercise, side));
    }
  },
);

it("keeps bilateral exercises and unspecified sides free of invented side instructions", () => {
  expect(beginLine(getExercise("sit_to_stand"), null)).toBe(BEGIN);
  expect(getReadyLine(getExercise("sit_to_stand"), null)).toBe(getReadyText(getExercise("sit_to_stand")));
  expect(beginLine(getExercise("side_leg_raise"), null)).toBe(BEGIN);
});
