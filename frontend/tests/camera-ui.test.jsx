import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
vi.mock("@mediapipe/tasks-vision", () => ({ PoseLandmarker: { POSE_CONNECTIONS: [
  { start: 11, end: 12 }, { start: 23, end: 25 }, { start: 0, end: 1 },
] } }));
vi.mock("../src/lib/speech.js", () => ({ speak: vi.fn(), stopSpeaking: vi.fn(), canSpeak: () => false,
  isSoundOn: () => true, setSoundOn: vi.fn() }));
import CameraSetup from "../src/components/session/CameraSetup.jsx";
import CameraView from "../src/components/session/CameraView.jsx";
import { EXERCISES } from "../src/data/exercises.js";
import { speak } from "../src/lib/speech.js";

let callbacks, camera, context;
function person() {
  const p = Array.from({ length: 33 }, () => ({ x: .5, y: .5, visibility: .9 }));
  p[0].y = .1; p[27].y = p[28].y = .9;
  return { landmarks: [p] };
}
beforeEach(() => {
  vi.useFakeTimers(); callbacks = new Set();
  context = Object.fromEntries(["clearRect", "beginPath", "moveTo", "lineTo", "stroke", "arc", "fill", "drawImage"].map((name) => [name, vi.fn()]));
  context.getImageData = vi.fn(() => ({ data: new Uint8ClampedArray([0, 0, 0, 255]) }));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context);
  camera = { status: "idle", problem: null, preload: vi.fn().mockResolvedValue(), start: vi.fn(), stop: vi.fn(),
    attach: vi.fn(), videoRef: { current: { videoWidth: 1280, videoHeight: 720, readyState: 1 } },
    subscribe: vi.fn((callback) => { callbacks.add(callback); return () => callbacks.delete(callback); }) };
});
const mount = (props = {}) => render(<MemoryRouter><CameraSetup exercise={EXERCISES.sit_to_stand} camera={camera} {...props} /></MemoryRouter>);
const emit = (result, now) => act(() => { for (const callback of callbacks) callback(result, now); });

it("preloads, explains privacy, starts on request, and disables duplicate starts", async () => {
  const { rerender } = mount();
  expect(camera.preload).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "Turn on camera" })); expect(camera.start).toHaveBeenCalledOnce();
  camera.status = "starting";
  rerender(<MemoryRouter><CameraSetup exercise={EXERCISES.sit_to_stand} camera={camera} /></MemoryRouter>);
  expect(screen.getByRole("button", { name: /Starting camera/ })).toBeDisabled();
  await act(async () => {});
});
it.each([["denied", "The camera is blocked"], ["notfound", "We could not find a camera"],
  ["inuse", "Another app is using the camera"], ["lost", "The camera stopped"],
  ["model", "Body tracking did not load"], ["unsupported", "This browser cannot use the camera"],
  ["mystery", "The camera did not start"]])("offers recovery for %s", async (problem, title) => {
  camera.status = "error"; camera.problem = problem; const manual = vi.fn(); mount({ onManual: manual });
  expect(screen.getByRole("heading", { name: title })).toHaveFocus();
  const retry = screen.queryByRole("button", { name: "Try again" });
  if (problem === "unsupported") expect(retry).toBeNull();
  else { fireEvent.click(retry); expect(camera.start).toHaveBeenCalledOnce(); }
  fireEvent.click(screen.getByRole("button", { name: "Use tap-to-count instead" })); expect(manual).toHaveBeenCalledOnce();
  await act(async () => {});
});
it("settles instructions, repeats coaching, and advances only after sustained framing", async () => {
  camera.status = "ready"; const ready = vi.fn(), manual = vi.fn(); mount({ onReady: ready, onManual: manual });
  emit({ landmarks: [] }, 0); emit({ landmarks: [] }, 900);
  expect(screen.getByText("Step in front of the camera")).toBeInTheDocument();
  act(() => vi.advanceTimersByTime(8000));
  expect(speak).toHaveBeenCalledWith("Step in front of the camera");
  emit(person(), 1000); emit({ landmarks: [] }, 1100); emit(person(), 1200); emit(person(), 2100);
  expect(ready).not.toHaveBeenCalled();
  emit(person(), 2800); emit(person(), 2900);
  act(() => vi.advanceTimersByTime(2499)); expect(ready).not.toHaveBeenCalled();
  act(() => vi.advanceTimersByTime(1)); expect(ready).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "Turn camera off" })); expect(camera.stop).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "Use tap-to-count instead" })); expect(manual).toHaveBeenCalledOnce();
  expect(context.stroke).toHaveBeenCalled(); expect(context.arc).toHaveBeenCalled();
  await act(async () => {});
});
it("prioritizes lighting in a dark room and cleans subscriptions on exit", async () => {
  camera.status = "ready"; camera.videoRef.current.readyState = 2;
  const { unmount } = mount(); emit({ landmarks: [] }, 0); emit({ landmarks: [] }, 900);
  expect(screen.getByText(/Turn on a light/)).toBeInTheDocument();
  unmount(); expect(callbacks.size).toBe(0); await act(async () => {});
});
it("drawing skips unavailable video and occluded body links", () => {
  render(<CameraView camera={camera} guide good />);
  camera.videoRef.current.videoWidth = 0; emit(person(), 0); expect(context.clearRect).not.toHaveBeenCalled();
  camera.videoRef.current.videoWidth = 640;
  const result = person(); result.landmarks[0][11].visibility = .1; result.landmarks[0][0].visibility = .1;
  emit(result, 1); expect(context.stroke).toHaveBeenCalled(); expect(context.arc).not.toHaveBeenCalled();
});
