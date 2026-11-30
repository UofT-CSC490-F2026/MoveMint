// Replays the committed, normal sit-to-stand sessions in data/frontend/landing through the fall detector:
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
      return readdirSync(dir).filter((n) => n.endsWith(".json")).map((n) => join(dir, n));
    } catch {
      return [];
    }
  })
  : [];

describe("fall detector on recorded sit-to-stand sessions", () => {
  it.skipIf(!files.length)("flags no falls in normal exercise", () => {
    const flagged = files.map((file) => ({ file, ...replay(JSON.parse(readFileSync(file, "utf8"))) }))
      .filter((r) => r.falls.length)
      .map((r) => `${r.file}: ${r.falls.map((f) => `${f.trigger}@${f.atMs}ms`).join(", ")}`);
    expect(flagged).toEqual([]);
  });

  it("turns recorded frames into pose results", () => {
    const image = Array.from({ length: 33 }, () => [0.5, 0.5, 0, 0.9, 1]);
    expect(frameResult({ n_poses: 1, image }).landmarks[0][11]).toEqual({ x: 0.5, y: 0.5, z: 0, visibility: 0.9, presence: 1 });
    expect(frameResult({ n_poses: 2, image: null }).landmarks).toHaveLength(2);
    expect(frameResult({ n_poses: 0, image: null }).landmarks).toEqual([]);
  });
});
