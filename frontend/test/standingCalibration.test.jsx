import { expect, it } from "vitest";
import { checkStandingCalibration } from "@/lib/pose/standingCalibration.js";
import { landmarkRows } from "@/lib/pose/pose.js";
import { pose } from "./poses.js";

function capture(depthSpread = 0, translate = false) {
  return Array.from({ length: 60 }, (_, i) => {
    const world = pose({ knee: 180 }).worldLandmarks[0];
    for (const j of [11, 12, 27, 28]) world[j].z = i % 2 ? depthSpread : -depthSpread;
    if (translate) for (const p of world) p.z += i / 10;
    return { n_poses: 1, t_ms: i * 50, world: landmarkRows(world) };
  });
}

it("accepts a stable capture and rejects depth variation hidden from image framing", () => {
  expect(checkStandingCalibration(capture(0.04)).ok).toBe(true);
  const failed = checkStandingCalibration(capture(0.064));
  expect(failed.status).toBe("not_still");
  expect(failed.motionStdM).toBeCloseTo(0.064);
});

it("uses hip-relative positions, matching backend normalization", () => {
  expect(checkStandingCalibration(capture(0, true)).ok).toBe(true);
});

it("keeps short and poorly tracked captures in calibration", () => {
  expect(checkStandingCalibration(capture().slice(0, 10)).status).toBe("too_few_frames");
  const frames = capture();
  for (const frame of frames.slice(0, 10)) frame.world[28][3] = 0.1;
  expect(checkStandingCalibration(frames).status).toBe("joints_not_visible");
});
