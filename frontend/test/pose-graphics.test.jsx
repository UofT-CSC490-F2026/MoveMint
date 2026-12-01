import { expect, it, vi } from "vitest";

vi.mock("@mediapipe/tasks-vision", () => ({
  FilesetResolver: { forVisionTasks: vi.fn().mockResolvedValue({}) },
  PoseLandmarker: { createFromOptions: vi.fn() },
}));
import { FilesetResolver, PoseLandmarker } from "@mediapipe/tasks-vision";
import { createLandmarker } from "@/lib/pose/pose.js";

it("rejects missing WebGL before creating a MediaPipe graph", async () => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  await expect(createLandmarker()).rejects.toHaveProperty("name", "WebGLUnavailableError");
  expect(FilesetResolver.forVisionTasks).not.toHaveBeenCalled();
  expect(PoseLandmarker.createFromOptions).not.toHaveBeenCalled();
});

it("releases the probe context and retains CPU fallback when GPU initialization fails", async () => {
  const loseContext = vi.fn();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
    isContextLost: () => false,
    getExtension: () => ({ loseContext }),
  });
  const landmarker = {};
  PoseLandmarker.createFromOptions.mockRejectedValueOnce(new Error("GPU failed")).mockResolvedValueOnce(landmarker);
  await expect(createLandmarker()).resolves.toEqual({ landmarker, delegate: "CPU" });
  expect(loseContext).toHaveBeenCalledOnce();
  expect(PoseLandmarker.createFromOptions.mock.calls.at(-1)[1].baseOptions.delegate).toBe("CPU");
});
