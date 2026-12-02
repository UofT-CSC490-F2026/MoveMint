import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { pose } from "./poses.js";
import { getExercise } from "@/data/exercises.js";

const { stream } = vi.hoisted(() => ({ stream: vi.fn() }));
vi.mock("@/api/index.js", () => ({
  streamCoaching: stream,
  getSpeechAudio: vi.fn().mockRejectedValue({ code: "speech_off" }),
}));

const RETRY = "Let's try that one again.";
const CUE = "Lower back toward the chair comfortably.";
let spoken;

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubEnv("VITE_USE_MOCKS", "false");
  localStorage.setItem("movemint.sound", "on");
  spoken = vi.spyOn(window.speechSynthesis, "speak").mockImplementation((line) => {
    line.onstart?.();
    line.onend();
  });
  stream.mockReset();
});
afterEach(() => {
  window.speechSynthesis.speaking = false;
});

const lines = () => spoken.mock.calls.map(([line]) => line.text);
const advance = (ms) => act(() => vi.advanceTimersByTimeAsync(ms));

async function prepare() {
  let options;
  stream.mockImplementation((_, next) => {
    options = next;
    return new Promise((resolve) => next.signal.addEventListener("abort", resolve, { once: true }));
  });
  const { default: LiveSession } = await import("@/components/session/LiveSession.jsx");
  let listener;
  let now = 0;
  const camera = {
    status: "ready",
    attach() {},
    delegate: () => "GPU",
    videoRef: { current: { videoWidth: 1280, videoHeight: 720 } },
    subscribe(fn) {
      listener = fn;
      return () => {};
    },
  };
  const ui = render(
    <MemoryRouter>
      <LiveSession
        exercise={getExercise("sit_to_stand")}
        target={{ reps: 2 }}
        camera={camera}
        coaching
        onFinish={vi.fn()}
        onUnwell={vi.fn()}
        onManual={vi.fn()}
      />
    </MemoryRouter>,
  );
  const feed = (ms, settings = {}) =>
    act(() => {
      const end = now + ms;
      for (; now < end; now += 33)
        listener(settings === null ? { landmarks: [], worldLandmarks: [] } : pose(settings), now, {});
    });
  const emit = (event) => act(() => options.onEvent(event));
  const assess = (repIndex = 0, correct = false) =>
    emit({
      type: "snapshot",
      summary: {
        form_analysis: { status: "ready" },
        reps: [
          {
            rep_index: repIndex,
            end_ms: now,
            assessment: { status: "assessed", predicted_correct: correct, needs_review: !correct },
          },
        ],
      },
    });
  const cue = (repIndex = 0, text = CUE) =>
    emit({
      type: "rep_feedback",
      rep_index: repIndex,
      feedback: { status: "generated", summary: text },
    });
  const attempt = async () => {
    feed(500, { knee: 135 });
    feed(700);
    await advance(150);
  };
  await advance(5000);
  feed(3300);
  await attempt();
  expect(stream).toHaveBeenCalledOnce();
  return { ...ui, feed, emit, assess, cue, attempt };
}

describe("missing coaching cue", () => {
  it.each(["no event", "empty summary"])("speaks one retry after four seconds with %s", async (scenario) => {
    const session = await prepare();
    session.assess();
    if (scenario === "empty summary") session.cue(0, " ");
    await advance(3999);
    expect(lines()).not.toContain(RETRY);
    await advance(1);
    expect(lines().filter((line) => line === RETRY)).toHaveLength(1);
    await advance(46000); // the later stream timeout must not repeat the retry
    expect(lines().filter((line) => line === RETRY)).toHaveLength(1);
  });

  it("does not speak a retry when a correction arrives", async () => {
    const session = await prepare();
    session.assess();
    await advance(1000);
    session.cue();
    await advance(5000);
    expect(lines()).toContain(CUE);
    expect(lines()).not.toContain(RETRY);
  });

  it("speaks a retry immediately when the stream reports feedback failure", async () => {
    const session = await prepare();
    session.assess();
    session.emit({ type: "rep_feedback", rep_index: 0, feedback: { status: "error", message: "No cue" } });
    expect(lines().filter((line) => line === RETRY)).toHaveLength(1);
    await advance(5000);
    expect(lines().filter((line) => line === RETRY)).toHaveLength(1);
  });

  it.each(["pause", "stop", "unwell", "unmount"])("cancels the pending retry on %s", async (action) => {
    const session = await prepare();
    session.assess();
    if (action === "unmount") session.unmount();
    else if (action === "unwell") fireEvent.click(screen.getByRole("button", { name: "I feel unwell" }));
    else {
      fireEvent.click(screen.getByRole("button", { name: /^pause$/i }));
      if (action === "stop") fireEvent.click(screen.getByRole("button", { name: /^stop$/i }));
    }
    await advance(5000);
    expect(lines()).not.toContain(RETRY);
  });

  it("discards a queued retry when a correct attempt arrives before it can play", async () => {
    const session = await prepare();
    session.assess();
    let held;
    spoken.mockImplementation((line) => {
      line.onstart?.();
      if (line.text === "Another instruction") {
        held = line;
        window.speechSynthesis.speaking = true;
      } else line.onend();
    });
    const { speak } = await import("@/lib/speech/speech.js");
    act(() => speak("Another instruction", { urgent: true }));
    await advance(4000);
    expect(lines()).not.toContain(RETRY);
    session.assess(1, true);
    act(() => {
      window.speechSynthesis.speaking = false;
      held.onend();
    });
    expect(lines()).not.toContain(RETRY);
    expect(lines().at(-1)).toBe("1");
  });

  it("warns again for a new rejected attempt even if the form state was already incorrect", async () => {
    const session = await prepare();
    session.assess();
    await advance(4000);
    session.assess(1);
    session.cue(0); // an obsolete cue must not cancel the newer attempt's retry
    await advance(4000);
    expect(lines().filter((line) => line === RETRY)).toHaveLength(2);
    expect(lines()).not.toContain(CUE);
  });

  it("respects a tuned delay so a five-second correction can arrive without a retry first", async () => {
    vi.stubEnv("VITE_COACHING_RETRY_MS", "7000");
    const session = await prepare();
    session.assess();
    await advance(5000);
    expect(lines()).not.toContain(RETRY);
    session.cue();
    await advance(5000);
    expect(lines()).toContain(CUE);
    expect(lines()).not.toContain(RETRY);
  });

  it("holds retries while tracking is lost and speaks once tracking and safety settle", async () => {
    const session = await prepare();
    session.assess();
    session.feed(1800, null);
    await advance(4000);
    expect(lines()).not.toContain(RETRY);
    session.feed(100);
    await advance(2999);
    expect(lines()).not.toContain(RETRY);
    await advance(1001);
    expect(lines()).toContain(RETRY);
  });

  it("holds a real cue received during the safety window rather than dropping it", async () => {
    const session = await prepare();
    session.feed(600, { hands: true });
    session.feed(500); // hand-down safety prompt
    await session.attempt(); // a fresh stream after the safety cancellation
    session.assess();
    session.cue();
    expect(lines()).not.toContain(CUE);
    await advance(3000);
    expect(lines()).toContain(CUE);
    expect(lines()).not.toContain(RETRY);
  });
});
