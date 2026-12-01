import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/pose/pose.js", () => ({ createLandmarker: vi.fn() }));
import { createLandmarker } from "@/lib/pose/pose.js";
import { useCamera } from "@/hooks/useCamera.js";

function cameraStream() {
  const track = { stop: vi.fn() };
  const stream = { getTracks: () => [track], getVideoTracks: () => [track] };
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: vi.fn().mockResolvedValue(stream) } });
  return track;
}

describe("camera tracking failures", () => {
  it("reports missing graphics support and releases the camera", async () => {
    const track = cameraStream();
    createLandmarker.mockRejectedValueOnce(Object.assign(new Error("No context"), { name: "WebGLUnavailableError" }));
    const { result } = renderHook(useCamera);
    await act(async () => result.current.start());
    expect(result.current.status).toBe("error");
    expect(result.current.problem).toBe("graphics");
    expect(track.stop).toHaveBeenCalledOnce();
  });

  it("stops a broken graph after its first frame and recreates it on retry", async () => {
    const track = cameraStream();
    const failed = {
      detectForVideo: vi.fn(() => {
        throw new TypeError("activeTexture");
      }),
      close: vi.fn(),
    };
    const replacement = { detectForVideo: vi.fn(), close: vi.fn() };
    createLandmarker
      .mockResolvedValueOnce({ landmarker: failed, delegate: "GPU" })
      .mockResolvedValueOnce({ landmarker: replacement, delegate: "CPU" });
    const { result } = renderHook(useCamera);
    await act(async () => result.current.start());
    const video = { readyState: 2, play: () => Promise.resolve(), requestVideoFrameCallback: vi.fn() };
    act(() => result.current.attach(video));
    const step = video.requestVideoFrameCallback.mock.calls[0][0];
    act(() => step(100));
    expect(result.current.problem).toBe("tracking");
    expect(track.stop).toHaveBeenCalledOnce();
    expect(failed.close).toHaveBeenCalledOnce();
    expect(video.requestVideoFrameCallback).toHaveBeenCalledOnce(); // no further inference queued
    act(() => step(110));
    expect(failed.detectForVideo).toHaveBeenCalledOnce();
    await act(async () => result.current.start());
    expect(result.current.status).toBe("ready");
    expect(result.current.delegate()).toBe("CPU");
  });
});
