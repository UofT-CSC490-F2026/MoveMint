// Replays the team's own normal sit-to-stand recordings in data/frontend/landing (git-ignored, so only on a
// machine that has them; CI skips this check) through the fall detector:
// normal exercise must never be flagged as a fall. Only these participants' folders are used: other
// folders may hold local test sessions with pretend falls. Skipped when the recordings aren't there.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { frameResult, replay } from "../scripts/fall-replay.js";

const LANDING = join(import.meta.dirname, "../../data/frontend/landing");
const NORMAL_EXERCISE = ["demo-user", "pf66394cc064e1ee3"];
const files = existsSync(LANDING)
  ? NORMAL_EXERCISE.flatMap((who) => {
      const dir = join(LANDING, who);
      try {
        return readdirSync(dir)
          .filter((n) => n.endsWith(".json"))
          .map((n) => join(dir, n));
      } catch {
        return [];
      }
    })
  : [];

describe("fall detector on recorded sit-to-stand sessions", () => {
  it.skipIf(!files.length)("flags no falls in normal exercise", () => {
    const flagged = files
      .map((file) => ({ file, ...replay(JSON.parse(readFileSync(file, "utf8"))) }))
      .filter((r) => r.falls.length)
      .map((r) => `${r.file}: ${r.falls.map((f) => `${f.trigger}@${f.atMs}ms`).join(", ")}`);
    expect(flagged).toEqual([]);
  });

  it("turns recorded frames into pose results", () => {
    const image = Array.from({ length: 33 }, () => [0.5, 0.5, 0, 0.9, 1]);
    expect(frameResult({ n_poses: 1, image }).landmarks[0][11]).toEqual({
      x: 0.5,
      y: 0.5,
      z: 0,
      visibility: 0.9,
      presence: 1,
    });
    expect(frameResult({ n_poses: 2, image: null }).landmarks).toHaveLength(2);
    expect(frameResult({ n_poses: 0, image: null }).landmarks).toEqual([]);
  });
});

// UR Fall Detection Dataset poses (data_pipeline/fall_videos.py; CC BY-NC-SA, never committed). Clips stop
// soon after the fall, so each is continued 10 s by repeating its last frame: someone staying where they are.
// Guards the measured results: falls caught, and no flag for everyday activities that never lie down.
// Lying down on purpose looks like lying after a fall and is not counted against the detector.
const URFALL = join(import.meta.dirname, "../../data/external/urfall/recordings");
const urfall = (kind) =>
  existsSync(join(URFALL, kind))
    ? readdirSync(join(URFALL, kind))
        .filter((n) => n.endsWith(".json"))
        .map((n) => JSON.parse(readFileSync(join(URFALL, kind, n), "utf8")))
    : [];

describe("fall detector on UR Fall clips (when downloaded)", () => {
  const falls = urfall("fall");
  const adls = urfall("adl");
  it.skipIf(!falls.length)("catches at least 28 of 30 falls when the person stays down", () => {
    const caught = falls.filter((r) => replay(r, { holdMs: 10000 }).falls.length);
    expect(caught.length).toBeGreaterThanOrEqual(28);
  });
  it.skipIf(!adls.length)("flags no everyday activity that never lies down, as recorded", () => {
    const flagged = adls
      .filter((r) => !r.frames.some((f) => f.label === 1))
      .filter((r) => replay(r).falls.length)
      .map((r) => r.sequence);
    expect(flagged).toEqual([]);
  });
});
