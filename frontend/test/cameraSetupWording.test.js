// Every camera counter says how its exercise is set up, so the camera screens match the exercise.
import { describe, expect, it } from "vitest";
import { COUNTERS, cameraSetup } from "../src/lib/counters/index.js";
import { EXERCISES } from "../src/data/exercises.js";
import { getReadyLine, sessionLines } from "../src/lib/spokenLines.js";

const FIELDS = ["getReady", "place", "clinicSpace", "clinicPlace", "repsName"];

describe("camera setup wording", () => {
  it.each(Object.keys(COUNTERS))("the %s counter has setup wording", (id) => {
    const { setup } = COUNTERS[id];
    for (const field of FIELDS) expect(setup?.[field], field).toMatch(/\S/);
    expect([null, "behind", "beside"]).toContain(setup.chair);
    expect(setup.measures.length).toBeGreaterThan(0);
  });

  it("only exercises with a chair mention one", () => {
    for (const exercise of Object.values(EXERCISES).filter((e) => e.camera)) {
      const setup = cameraSetup(exercise);
      const text = [...FIELDS.map((f) => setup[f]), getReadyLine(exercise)].join(" ");
      if (!setup.chair) expect(text, exercise.id).not.toMatch(/chair/i);
    }
  });

  it("arm raises get ready with their arms down, with no chair", () => {
    const lines = sessionLines(EXERCISES.arm_abduction, { reps: 10 }, { live: true });
    expect(lines).toContain(getReadyLine(EXERCISES.arm_abduction));
    expect(lines.join(" ")).not.toMatch(/chair/);
    expect(getReadyLine(EXERCISES.sit_to_stand)).toMatch(/^Get ready\. Stand tall in front of your chair\. /);
  });
});
