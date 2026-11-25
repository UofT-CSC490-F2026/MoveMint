import { act, renderHook } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
const create = vi.hoisted(() => vi.fn());
vi.mock("../src/lib/pose.js", () => ({ createLandmarker: create }));
import { useCamera } from "../src/lib/useCamera.js";

let track, stream, landmarker, media;
beforeEach(() => {
  track = { stop: vi.fn(), onended: null };
  stream = { getTracks: () => [track], getVideoTracks: () => [track] };
  landmarker = { close: vi.fn(), detectForVideo: vi.fn(() => ({ landmarks: [] })) };
  create.mockResolvedValue({ landmarker, delegate: "CPU" });
  media = { getUserMedia: vi.fn().mockResolvedValue(stream) };
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: media });
  vi.spyOn(console, "warn").mockImplementation(() => {});
});

it("starts, reuses preload, and cleans up tracks/model on unmount", async () => {
  const { result, unmount } = renderHook(useCamera);
  expect(result.current.status).toBe("idle"); expect(result.current.delegate()).toBeNull();
  await act(async () => { await result.current.preload(); await result.current.start(); });
  expect(create).toHaveBeenCalledOnce(); expect(result.current.status).toBe("ready");
  expect(result.current.delegate()).toBe("CPU");
  unmount(); expect(track.stop).toHaveBeenCalledOnce(); expect(landmarker.close).toHaveBeenCalledOnce();
});
it.each([["NotAllowedError", "denied"], ["SecurityError", "denied"], ["NotFoundError", "notfound"],
  ["OverconstrainedError", "notfound"], ["NotReadableError", "inuse"], ["AbortError", "inuse"], ["Other", "unknown"]])(
  "classifies %s for an actionable error screen", async (name, problem) => {
    media.getUserMedia.mockRejectedValue({ name });
    const { result } = renderHook(useCamera);
    await act(async () => result.current.start());
    expect(result.current.status).toBe("error"); expect(result.current.problem).toBe(problem);
  },
);
it("handles unsupported browsers, model failure/retry, and unplugging", async () => {
  const { result } = renderHook(useCamera);
  media.getUserMedia = undefined;
  await act(async () => result.current.start()); expect(result.current.problem).toBe("unsupported");
  media.getUserMedia = vi.fn().mockResolvedValue(stream);
  create.mockRejectedValueOnce(new Error("download"));
  await act(async () => result.current.start()); expect(result.current.problem).toBe("model");
  expect(track.stop).toHaveBeenCalled();
  await act(async () => result.current.start()); expect(result.current.status).toBe("ready");
  act(() => track.onended()); expect(result.current.problem).toBe("lost");
  act(() => result.current.stop()); expect(result.current.status).toBe("idle");
});
it("closes a model that resolves after unmount", async () => {
  let resolve;
  create.mockReturnValue(new Promise((r) => { resolve = r; }));
  const { result, unmount } = renderHook(useCamera);
  const pending = result.current.preload(); unmount();
  await act(async () => { resolve({ landmarker, delegate: "CPU" }); await pending; });
  expect(landmarker.close).toHaveBeenCalledOnce();
});
it("detects on new timestamps only, isolates frame errors, and unsubscribes", async () => {
  const { result } = renderHook(useCamera);
  await act(async () => result.current.start());
  let step;
  const video = { srcObject: null, readyState: 2, muted: false, play: vi.fn().mockResolvedValue(),
    requestVideoFrameCallback: vi.fn((callback) => { step = callback; }) };
  const listener = vi.fn();
  const unsubscribe = result.current.subscribe(listener);
  act(() => result.current.attach(video));
  step(10, { presentedFrames: 1 }); step(10); step(9);
  expect(listener).toHaveBeenCalledOnce();
  landmarker.detectForVideo.mockImplementationOnce(() => { throw new Error("bad frame"); }); step(11);
  expect(listener).toHaveBeenCalledOnce();
  unsubscribe(); step(12); expect(listener).toHaveBeenCalledOnce();
  act(() => result.current.stop()); expect(video.srcObject).toBeNull();
  const calls = video.requestVideoFrameCallback.mock.calls.length;
  step(13); expect(video.requestVideoFrameCallback).toHaveBeenCalledTimes(calls);
  act(() => result.current.attach(null));
});
