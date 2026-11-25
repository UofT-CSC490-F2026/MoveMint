import { beforeEach, expect, it, vi } from "vitest";
const sdk = vi.hoisted(() => ({ files: vi.fn(), create: vi.fn() }));
vi.mock("@mediapipe/tasks-vision", () => ({
  FilesetResolver: { forVisionTasks: sdk.files }, PoseLandmarker: { createFromOptions: sdk.create },
}));
import { buildPayload, createLandmarker, createRepCounter, kneeAngle, landmarkRows, NUM_POSES } from "../src/lib/pose.js";

beforeEach(() => { sdk.files.mockResolvedValue("wasm"); });

it("loads GPU first and falls back to CPU after a delegate failure", async () => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  sdk.create.mockRejectedValueOnce(new Error("GPU unavailable")).mockResolvedValueOnce("cpu-model");
  expect(await createLandmarker()).toEqual({ landmarker: "cpu-model", delegate: "CPU" });
  expect(sdk.create.mock.calls.map(([, options]) => options.baseOptions.delegate)).toEqual(["GPU", "CPU"]);
});
it("returns GPU when available and propagates complete model failure", async () => {
  sdk.create.mockResolvedValueOnce("gpu-model");
  expect((await createLandmarker()).delegate).toBe("GPU");
  vi.spyOn(console, "warn").mockImplementation(() => {});
  sdk.create.mockRejectedValue(new Error("download failed"));
  await expect(createLandmarker()).rejects.toThrow("download failed");
});
it("serializes finite coordinates with five decimals and missing confidence as null", () => {
  expect(landmarkRows([{ x: .1234567, y: NaN, z: Infinity }, { x: 0, y: 1, z: -1, visibility: .999999, presence: null }]))
    .toEqual([[.12346, null, null, null, null], [0, 1, -1, 1, null]]);
});
it("measures straight and bent knees and rejects degenerate geometry", () => {
  expect(Number.isNaN(kneeAngle(null))).toBe(true);
  const p = Array.from({ length: 33 }, () => ({ x: 0, y: 0, z: 0 }));
  for (const offset of [0, 1]) {
    p[23 + offset] = { x: 0, y: 0, z: 0 };
    p[25 + offset] = { x: 0, y: 1, z: 0 };
    p[27 + offset] = { x: 0, y: 2, z: 0 };
  }
  expect(kneeAngle(p)).toBe(180);
  p[27] = p[28] = { x: 1, y: 1, z: 0 };
  expect(kneeAngle(p)).toBe(90);
  p[27] = p[28] = p[25];
  expect(Number.isNaN(kneeAngle(p))).toBe(true);
});
it("counts one stand-up only after each confirmed seated state", () => {
  const counter = createRepCounter();
  expect(counter.state).toBeNull();
  counter.update(100, 0); counter.update(100, 200);
  expect(counter.state).toBe("seated");
  counter.update(180, 400);
  expect(counter.update(180, 599)).toBe(0);
  expect(counter.update(180, 600)).toBe(1);
  expect(counter.update(180, 900)).toBe(1);
  counter.update(100, 1000); counter.update(100, 1200);
  counter.update(180, 1400);
  expect(counter.update(180, 1600)).toBe(2);
});
it("does not count initial standing, noise, transition angles, or a failed detection", () => {
  const c = createRepCounter();
  c.update(180, 0); c.update(180, 200);
  c.update(100, 210); c.update(180, 220);
  for (const knee of [NaN, 120, 150, 140]) expect(c.update(knee, 400)).toBe(0);
});
it("builds the versioned backend contract including calibration and optional camera view", () => {
  const args = { sessionId: "session", participantId: "person", capturedAt: "2026-11-25T12:00:00Z",
    frames: [], video: { videoWidth: 1280, videoHeight: 720 }, delegate: "CPU", timeSource: "performance" };
  expect(buildPayload(args)).toMatchObject({ payload_version: "1", exercise_id: "sit_to_stand", camera_view: null,
    calibration: null, client: { num_poses: NUM_POSES, video_width: 1280 } });
  expect(buildPayload({ ...args, calibrationMs: 3000, cameraView: "front" })).toMatchObject({
    camera_view: "front", calibration: { start_ms: 0, end_ms: 3000 }, session_id: "session" });
});
