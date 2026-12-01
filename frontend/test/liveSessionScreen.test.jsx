// The live camera screen (components/session/LiveSession.jsx) with a fake camera fed made-up poses.
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import LiveSession from "@/components/session/LiveSession.jsx";
import { pose } from "./poses.js";
import { getExercise } from "@/data/exercises.js";
import { beginLine, CALIBRATE, getReadyLine } from "@/lib/speech/spokenLines.js";
import { setSoundOn, speak } from "@/lib/speech/speech.js";

const EXERCISE = {
  id: "sit_to_stand",
  kind: "reps",
  name: "Sit to stand",
  defaultTarget: { reps: 10 },
  camera: { counter: "sit_to_stand", view: "front" },
};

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
  // Most screen tests run silently; voice sequencing is covered separately below.
  if (localStorage.getItem("movemint.sound") === null) localStorage.setItem("movemint.sound", "off");
  const calls = { onFinish: vi.fn(), onUnwell: vi.fn(), onManual: vi.fn() };
  render(
    <MemoryRouter>
      <LiveSession
        exercise={EXERCISE}
        target={{ reps: 2 }}
        stepLabel="Exercise 2 of 3"
        camera={camera}
        {...calls}
        {...props}
      />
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
  it("continues the count-in after another line interrupts its spoken setup", () => {
    vi.useFakeTimers();
    localStorage.setItem("movemint.sound", "on");
    const spoken = [];
    vi.spyOn(window.speechSynthesis, "speak").mockImplementation((line) => spoken.push(line));
    const camera = fakeCamera();
    show(camera);
    act(() => speak("Another prompt", { urgent: true }));
    expect(spoken.map((line) => line.text)).toEqual([getReadyLine(EXERCISE), "Another prompt"]);
    act(() => spoken.at(-1).onend());
    expect(spoken.at(-1).text).toBe("5");
    act(() => setSoundOn(false));
    countIn();
    camera.feed(3100, () => pose());
    expect(screen.getByText("Now begin")).toBeInTheDocument();
  });

  it("does not speak a framing and recalibration message twice for the same frame", () => {
    vi.useFakeTimers();
    localStorage.setItem("movemint.sound", "on");
    const spoken = [];
    vi.spyOn(window.speechSynthesis, "speak").mockImplementation((line) => {
      spoken.push(line);
      if (!line.text.startsWith("Step back")) line.onend();
    });
    const camera = fakeCamera();
    show(camera);
    countIn();
    camera.feed(1000, () => pose());
    camera.feed(34, () => pose({ size: 1.6 }));
    const warning = spoken.at(-1);
    expect(warning.text).toMatch(/^Step back/);
    act(() => warning.onend());
    expect(spoken.filter((line) => line.text === warning.text)).toHaveLength(1);
  });
  it("continues silently when muted during the setup instruction", () => {
    vi.useFakeTimers();
    localStorage.setItem("movemint.sound", "on");
    const camera = fakeCamera();
    show(camera);
    expect(screen.queryByText("5")).not.toBeInTheDocument();
    act(() => setSoundOn(false));
    expect(screen.getByText("5")).toBeInTheDocument();
    countIn();
    camera.feed(3100, () => pose());
    expect(screen.getByText("Now begin")).toBeInTheDocument();
  });

  it("keeps stop-hand detection active while the calibration instruction is still speaking", () => {
    vi.useFakeTimers();
    localStorage.setItem("movemint.sound", "on");
    vi.spyOn(window.speechSynthesis, "speak").mockImplementation((utterance) => {
      utterance.onstart?.();
      if (utterance.text !== CALIBRATE) utterance.onend();
    });
    const camera = fakeCamera();
    const { onFinish } = show(camera);
    countIn();
    camera.feed(3100, () => pose());
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "0");
    camera.feed(2100, () => pose({ hands: true }));
    expect(onFinish).toHaveBeenCalledWith(
      expect.objectContaining({
        stoppedEarly: true,
        recording: expect.objectContaining({ payload: null }),
      }),
    );
  });

  it("keeps fall detection active while waiting for the calibration instruction", () => {
    vi.useFakeTimers();
    localStorage.setItem("movemint.sound", "on");
    vi.spyOn(window.speechSynthesis, "speak").mockImplementation((utterance) => {
      utterance.onstart?.();
      if (utterance.text !== CALIBRATE) utterance.onend();
    });
    const camera = fakeCamera();
    show(camera, { onFall: vi.fn() });
    countIn();
    camera.feed(1100, () => pose());
    camera.feed(1600, () => {
      const p = pose({ hipY: 0.8 });
      for (const i of [11, 12]) {
        p.landmarks[0][i].x += 0.2;
        p.landmarks[0][i].y = 0.78;
      }
      return p;
    });
    expect(screen.getByRole("heading", { name: "Are you okay?" })).toBeInTheDocument();
  });

  it("cancels the spoken setup without starting the countdown when paused", () => {
    vi.useFakeTimers();
    localStorage.setItem("movemint.sound", "on");
    const spoken = vi.spyOn(window.speechSynthesis, "speak");
    show(fakeCamera());
    expect(spoken).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: /pause/i }));
    act(() => vi.advanceTimersByTime(30000));
    expect(spoken).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  });

  it("finishes the stillness instructions before counting and only announces begin after calibration", () => {
    vi.useFakeTimers();
    localStorage.setItem("movemint.sound", "on");
    const spoken = [];
    vi.spyOn(window.speechSynthesis, "speak").mockImplementation((utterance) => spoken.push(utterance));
    const camera = fakeCamera();
    show(camera);

    expect(spoken.map((line) => line.text)).toEqual([getReadyLine(EXERCISE)]);
    act(() => vi.advanceTimersByTime(2000));
    expect(spoken).toHaveLength(1); // the setup sentence is still playing
    expect(screen.getByText(/Stay standing still while we check/)).toBeInTheDocument();
    act(() => spoken[0].onend());
    // Even a slow spoken number must finish before the next one starts.
    act(() => vi.advanceTimersByTime(1500));
    expect(spoken.at(-1).text).toBe("5");
    for (let n = 5; n >= 1; n -= 1) {
      expect(spoken.at(-1).text).toBe(String(n));
      act(() => spoken.at(-1).onend());
      act(() => vi.advanceTimersByTime(1000));
    }
    expect(spoken.map((line) => line.text)).toEqual([getReadyLine(EXERCISE), "5", "4", "3", "2", "1", CALIBRATE]);
    camera.feed(3100, () => pose());
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "0");
    act(() => spoken.at(-1).onend());
    camera.feed(2000, () => pose());
    expect(spoken.some((line) => /\bbegin\b/i.test(line.text))).toBe(false);
    camera.feed(1100, () => pose());
    expect(spoken.at(-1).text).toBe(beginLine(EXERCISE));
    expect(screen.getByText("Now begin")).toBeInTheDocument();
    sitThenStand(camera);
    expect(spoken.at(-1).text).toBe(beginLine(EXERCISE)); // the rep does not cut off the start cue
    act(() => spoken.at(-1).onend());
    expect(spoken.at(-1).text).toBe("1");
  });

  it.each([
    ["arm_abduction", "left", "Left arm"],
    ["arm_abduction", "right", "Right arm"],
    ["side_leg_raise", "left", "Left leg"],
    ["side_leg_raise", "right", "Right leg"],
  ])("announces the %s %s side before movement starts", (id, side, name) => {
    vi.useFakeTimers();
    localStorage.setItem("movemint.sound", "on");
    const spoken = [];
    vi.spyOn(window.speechSynthesis, "speak").mockImplementation((utterance) => {
      spoken.push(utterance.text);
      utterance.onend();
    });
    const camera = fakeCamera();
    show(camera, { exercise: getExercise(id), side });
    expect(spoken[0]).toMatch(new RegExp(`^${name}\\.`));
    countIn();
    camera.feed(3100, () => {
      const result = pose({ knee: 180 });
      const p = result.worldLandmarks[0];
      for (const [shoulder, elbow, wrist, x] of [
        [11, 13, 15, -0.18],
        [12, 14, 16, 0.18],
      ]) {
        p[shoulder] = { ...p[shoulder], x, y: -0.5 };
        p[elbow] = { ...p[elbow], x, y: -0.2 };
        p[wrist] = { ...p[wrist], x, y: 0.1 };
      }
      return result;
    });
    const begin = spoken.find((line) => line.includes("Now begin"));
    expect(begin).toBeDefined();
    expect(begin.indexOf(name)).toBeLessThan(begin.indexOf("Now begin"));
  });

  it("interrupts exercise for a possible fall and escalates once without finishing a rep", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const onFall = vi.fn();
    const { onFinish } = show(camera, { onFall, notifyFallContact: true });
    countIn();
    camera.feed(3700, () => pose());
    camera.feed(1600, () => {
      const p = pose({ hipY: 0.8 });
      for (const i of [11, 12]) {
        p.landmarks[0][i].x += 0.2;
        p.landmarks[0][i].y = 0.78;
      }
      return p;
    });
    expect(screen.getByRole("heading", { name: "Are you okay?" })).toHaveFocus();
    expect(screen.queryByRole("button", { name: /pause/i })).not.toBeInTheDocument();
    act(() => vi.advanceTimersByTime(90000));
    expect(onFall).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        resolution: "unanswered",
        notifyContact: true,
        eventId: expect.any(String),
      }),
    );
    camera.feed(3000, () => pose());
    expect(onFinish).not.toHaveBeenCalled();
    expect(onFall).toHaveBeenCalledTimes(1);
  });

  it("saying okay after a possible fall stops the set and preserves its recording", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const onFall = vi.fn();
    const { onFinish } = show(camera, { onFall });
    countIn();
    camera.feed(3700, () => pose());
    camera.feed(1600, () => {
      const p = pose({ hipY: 0.8 });
      for (const i of [11, 12]) {
        p.landmarks[0][i].x += 0.2;
        p.landmarks[0][i].y = 0.78;
      }
      return p;
    });
    fireEvent.click(screen.getByRole("button", { name: /I'm okay/ }));
    expect(onFinish).toHaveBeenCalledWith(
      expect.objectContaining({
        stoppedEarly: true,
        recording: expect.objectContaining({ payload: expect.objectContaining({ frames: expect.any(Array) }) }),
      }),
    );
    act(() => vi.advanceTimersByTime(40000));
    expect(onFall).not.toHaveBeenCalled();
  });

  it("counts in from 5, calibrates, counts each stand-up and finishes with a recording", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const { onFinish } = show(camera);
    expect(screen.getByText("5")).toBeInTheDocument();
    expect(screen.getByText("Camera on")).toBeInTheDocument();
    for (const name of [/pause/i, /unwell/i, /help/i]) expect(screen.getByRole("button", { name })).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(2000));
    expect(screen.getByText("3")).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(3000));
    expect(screen.getByRole("progressbar", { name: "Standing still" })).toBeInTheDocument();

    camera.feed(3100, () => pose());
    expect(screen.getByText("2 to do")).toBeInTheDocument();
    sitThenStand(camera);
    expect(screen.getByText("of 2")).toBeInTheDocument();
    expect(screen.getByText("1 of 2")).toBeInTheDocument(); // the screen-reader copy of the count
    sitThenStand(camera);
    camera.feed(4200, () => pose());

    expect(onFinish).toHaveBeenCalledTimes(1);
    const result = onFinish.mock.calls[0][0];
    expect(result).toMatchObject({
      exerciseId: "sit_to_stand",
      mode: "live",
      target: { reps: 2 },
      stoppedEarly: false,
      sides: [{ side: null, reps: 2, seconds: 0 }],
      recording: { liveReps: 2 },
    });
    expect(result.recording.payload).toMatchObject({
      payload_version: "1",
      calibration: { start_ms: 0, end_ms: 3000 },
      client: { live_rep_estimate: 2, video_width: 1280 },
    });
  });

  it("Stop (on the Pause screen) asks first, then finishes early; stopping during calibration sends no recording", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const { onFinish } = show(camera);
    countIn();
    camera.feed(1000, () => pose());
    fireEvent.click(screen.getByRole("button", { name: /^pause/i }));
    fireEvent.click(screen.getByRole("button", { name: /^stop/i }));
    fireEvent.click(screen.getByRole("button", { name: /keep going/i }));
    expect(onFinish).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /^pause/i }));
    fireEvent.click(screen.getByRole("button", { name: /^stop/i }));
    fireEvent.click(screen.getByRole("button", { name: /yes, stop/i }));
    expect(onFinish.mock.calls[0][0]).toMatchObject({ stoppedEarly: true, recording: { payload: null, liveReps: 0 } });
  });

  it("both hands held above the head finish early", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const { onFinish } = show(camera);
    countIn();
    camera.feed(3100, () => pose());
    expect(screen.getByText("To stop, raise both hands above your head.")).toBeInTheDocument();
    sitThenStand(camera);
    camera.feed(800, () => pose({ hands: true }));
    expect(screen.getByText("Keep both hands up to stop")).toBeInTheDocument();
    camera.feed(1200, () => pose({ hands: true }));
    expect(onFinish).toHaveBeenCalledTimes(1);
    expect(onFinish.mock.calls[0][0]).toMatchObject({
      stoppedEarly: true,
      sides: [{ side: null, reps: 1, seconds: 0 }],
    });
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

describe("the full-screen camera view", () => {
  it("keeps three buttons on screen; Stop is on the Pause screen, and the count is always shown", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const { onFinish } = show(camera);
    countIn();
    camera.feed(3100, () => pose());
    expect(screen.getByText("2 to do")).toBeInTheDocument(); // never a big zero
    for (const name of [/^pause/i, /unwell/i, /^help/i])
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^stop/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Camera view" })).not.toBeInTheDocument(); // no layout switch
    sitThenStand(camera);
    expect(screen.getByText("of 2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^pause/i }));
    fireEvent.click(screen.getByRole("button", { name: /^stop/i }));
    fireEvent.click(screen.getByRole("button", { name: /yes, stop/i }));
    expect(onFinish.mock.calls[0][0]).toMatchObject({
      stoppedEarly: true,
      sides: [{ side: null, reps: 1, seconds: 0 }],
    });
  });

  it("a counted one is shown as encouragement, not the number again", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    show(camera, { target: { reps: 6 } });
    countIn();
    camera.feed(3100, () => pose());
    sitThenStand(camera);
    expect(screen.getByText("Good")).toBeInTheDocument();
  });

  it("words on screen can be hidden, but safety words still show", () => {
    vi.useFakeTimers();
    localStorage.setItem("movemint.sound", "on");
    vi.spyOn(window.speechSynthesis, "speak").mockImplementation((utterance) => utterance.onend());
    localStorage.setItem("movemint.display", JSON.stringify({ captions: false }));
    const camera = fakeCamera();
    show(camera);
    expect(screen.queryByText(/Stand tall in front of your chair/)).not.toBeInTheDocument();
    countIn();
    camera.feed(3100, () => pose());
    expect(screen.queryByText("Now begin")).not.toBeInTheDocument();
    camera.feed(2000, () => ({ landmarks: [], worldLandmarks: [] }));
    expect(screen.getByText("I can’t see you")).toBeInTheDocument(); // spoken in full, shown short
  });

  it("words stay on screen while the sound is off, even if hidden in Settings", () => {
    vi.useFakeTimers();
    localStorage.setItem("movemint.display", JSON.stringify({ captions: false }));
    localStorage.setItem("movemint.sound", "off");
    show(fakeCamera());
    expect(screen.getByText(/Stand tall in front of your chair/)).toBeInTheDocument();
  });

  it("Help keeps its popup open over the paused exercise, with sound and tapping inside", () => {
    vi.useFakeTimers();
    const camera = fakeCamera();
    const { onManual } = show(camera);
    countIn();
    camera.feed(3100, () => pose());
    fireEvent.click(screen.getByRole("button", { name: /^help/i }));
    const dialog = screen.getByRole("dialog", { name: "Help with your exercise" });
    expect(dialog).toHaveTextContent("Change this screen");
    fireEvent.click(screen.getByRole("button", { name: "Back to my exercise" }));
    expect(screen.getAllByRole("button", { name: /carry on/i }).length).toBeGreaterThan(0); // closing Help doesn't resume
    fireEvent.click(screen.getAllByRole("button", { name: /^help/i })[0]);
    fireEvent.click(screen.getByRole("button", { name: "Count by tapping instead" }));
    expect(onManual).toHaveBeenCalled();
  });
});
