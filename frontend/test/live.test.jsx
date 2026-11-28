// The live camera screen (components/session/LiveSession.jsx) with a fake camera fed made-up poses.
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import LiveSession from "../src/components/session/LiveSession.jsx";
import { pose } from "./poses.js";

const EXERCISE = { id: "sit_to_stand", kind: "reps", name: "Sit to stand", defaultTarget: { reps: 10 } };

function fakeCamera(status = "ready") {
  const listeners = new Set();
  let t = 0;
  return {
    status,
    attach() {},
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    videoRef: { current: { videoWidth: 1280, videoHeight: 720 } },
    delegate: () => "GPU",
    stop: vi.fn(),
    start() {},
    preload() {},
    /** Send `ms` of frames at 30 fps, all made by make(). */
    feed(ms, make) {
      act(() => {
        for (const end = t + ms; t < end; t += 1000 / 30) for (const fn of listeners) fn(make(), t, {});
      });
    },
  };
}

function show(camera, props = {}) {
  const calls = { onFinish: vi.fn(), onUnwell: vi.fn(), onManual: vi.fn() };
  render(
    <MemoryRouter>
      <LiveSession exercise={EXERCISE} target={{ reps: 2 }} stepLabel="Exercise 2 of 3" camera={camera} {...calls} {...props} />
    </MemoryRouter>,
  );
  return calls;
}

const countIn = () => act(() => vi.advanceTimersByTime(5000));
const sitThenStand = (camera) => {
  camera.feed(400, () => pose({ knee: 90 }));
  camera.feed(400, () => pose({ knee: 170 }));
};

describe("live camera session", () => {
  it("counts in from 5, calibrates, counts each stand-up and finishes with a recording", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const { onFinish } = show(camera);
    expect(screen.getByText("5")).toBeInTheDocument();
    expect(screen.getByText("Camera on")).toBeInTheDocument();
    for (const name of [/pause/i, /stop/i, /unwell/i]) expect(screen.getByRole("button", { name })).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(2000));
    expect(screen.getByText("3")).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(3000));
    expect(screen.getByRole("progressbar", { name: "Standing still" })).toBeInTheDocument();

    camera.feed(3100, () => pose());
    expect(screen.getByText("of 2")).toBeInTheDocument();
    sitThenStand(camera);
    expect(screen.getByText("1 of 2")).toBeInTheDocument(); // the screen-reader copy of the count
    sitThenStand(camera);
    camera.feed(4200, () => pose());

    expect(onFinish).toHaveBeenCalledTimes(1);
    const result = onFinish.mock.calls[0][0];
    expect(result).toMatchObject({ exerciseId: "sit_to_stand", mode: "live", target: { reps: 2 }, stoppedEarly: false,
      sides: [{ side: null, reps: 2, seconds: 0 }], recording: { liveReps: 2 } });
    expect(result.recording.payload).toMatchObject({ payload_version: "1", calibration: { start_ms: 0, end_ms: 3000 },
      client: { live_rep_estimate: 2, video_width: 1280 } });
  });

  it("Stop asks first, then finishes early; stopping during calibration sends no recording", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const { onFinish } = show(camera);
    countIn();
    camera.feed(1000, () => pose());
    fireEvent.click(screen.getByRole("button", { name: /stop/i }));
    fireEvent.click(screen.getByRole("button", { name: /keep going/i }));
    expect(onFinish).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /stop/i }));
    fireEvent.click(screen.getByRole("button", { name: /yes, stop/i }));
    expect(onFinish.mock.calls[0][0]).toMatchObject({ stoppedEarly: true, recording: { payload: null, liveReps: 0 } });
  });

  it("a hand held above the head finishes early; the Stop button is still there", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const { onFinish } = show(camera);
    countIn();
    camera.feed(3100, () => pose());
    expect(screen.getByText("To stop, raise one hand above your head.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /stop/i })).toBeInTheDocument();
    sitThenStand(camera);
    camera.feed(800, () => pose({ hand: true }));
    expect(screen.getByText("Keep your hand up to stop")).toBeInTheDocument();
    camera.feed(1200, () => pose({ hand: true }));
    expect(onFinish).toHaveBeenCalledTimes(1);
    expect(onFinish.mock.calls[0][0]).toMatchObject({ stoppedEarly: true, sides: [{ side: null, reps: 1, seconds: 0 }] });
  });

  it("Pause holds the count-in; Carry on starts it again from 5", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    show(camera);
    act(() => vi.advanceTimersByTime(2000));
    fireEvent.click(screen.getByRole("button", { name: /pause/i }));
    act(() => vi.advanceTimersByTime(10000));
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: /carry on/i })[0]);
    expect(screen.getByText("5")).toBeInTheDocument();
  });

  it("I feel unwell stops straight away with what was done", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const { onUnwell, onFinish } = show(camera);
    countIn();
    camera.feed(3100, () => pose());
    sitThenStand(camera);
    fireEvent.click(screen.getByRole("button", { name: /unwell/i }));
    expect(onUnwell).toHaveBeenCalledWith({ exerciseId: "sit_to_stand", sides: [{ side: null, reps: 1, seconds: 0 }] });
    camera.feed(5000, () => pose());
    expect(onFinish).not.toHaveBeenCalled();
  });

  it("the camera can be turned off, and a failed camera offers tapping instead", () => {
    vi.useFakeTimers();
    const { onManual } = show(fakeCamera());
    fireEvent.click(screen.getByRole("button", { name: /turn camera off/i }));
    expect(onManual).toHaveBeenCalled();
  });

  it("a camera error offers tap-to-count", () => {
    const { onManual } = show(fakeCamera("error"));
    expect(screen.getByRole("heading", { name: "The camera stopped" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /tapping instead/i }));
    expect(onManual).toHaveBeenCalled();
  });
});

describe("camera view layouts", () => {
  it("opens in the saved view, and changing it mid-set keeps the count and is remembered", () => {
    vi.useFakeTimers();
    localStorage.setItem("movemint.display", JSON.stringify({ cameraLayout: "side" }));
    const camera = fakeCamera();
    show(camera);
    const pressed = () => screen.getByRole("group", { name: "Camera view" }).querySelector("[aria-pressed=true]");
    expect(pressed()).toHaveTextContent("Side by side");
    countIn();
    camera.feed(3100, () => pose());
    sitThenStand(camera);
    expect(screen.getByText("1 of 2")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Mirror/ }));
    expect(pressed()).toHaveTextContent("Mirror");
    expect(document.activeElement).toBe(pressed()); // focus stays on the switch, not lost
    expect(screen.getByText("1 of 2")).toBeInTheDocument(); // nothing restarted
    expect(screen.getByText("Camera on")).toBeInTheDocument();
    for (const name of [/pause/i, /^stop/i, /unwell/i]) expect(screen.getByRole("button", { name })).toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem("movemint.display")).cameraLayout).toBe("mirror");
    sitThenStand(camera);
    expect(screen.getByText("2 of 2")).toBeInTheDocument();
    localStorage.clear();
  });

  it("is big camera when nothing is chosen", () => {
    vi.useFakeTimers();
    localStorage.clear();
    show(fakeCamera());
    expect(screen.getByRole("button", { name: /^Big camera/ })).toHaveAttribute("aria-pressed", "true");
  });
});
