import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ASSESSMENT_TIMEOUT_MS, COACHING_TIMEOUT_MS, createLiveCoaching } from "@/lib/session/liveCoaching.js";
import { readFeedbackStream } from "@/lib/session/feedbackStream.js";
import { pose } from "./poses.js";
import { getExercise } from "@/data/exercises.js";

const cue = (text = "Lower back toward the chair comfortably.") => ({
  type: "rep_feedback",
  rep_index: 0,
  feedback: { status: "generated", summary: text },
});

function attempt(controller, start = 0) {
  controller.observe(170, start, () => ({ marker: start }));
  controller.observe(135, start + 100, () => ({ marker: start }));
  controller.observe(170, start + 200, () => ({ marker: start }));
  controller.observe(170, start + 550, () => ({ marker: start }));
}

describe("live coaching", () => {
  it("delivers a complete heuristic cue through the existing stream", async () => {
    vi.useFakeTimers();
    const onCue = vi.fn();
    const coach = createLiveCoaching({
      onCue,
      request: async (_, { onEvent }) => {
        onEvent({
          type: "rep_feedback",
          rep_index: 3,
          feedback: {
            status: "generated",
            source: "heuristic",
            selected: "depth",
            summary: "Please ease back toward your seated position.",
          },
        });
      },
    });
    coach.submit(() => ({ frames: [] }));
    await vi.advanceTimersByTimeAsync(150);
    expect(onCue).toHaveBeenCalledWith(
      expect.objectContaining({ source: "heuristic", heuristic: "depth", repIndex: 3 }),
    );
    coach.close();
  });

  it("sends shallow attempts, coalesces requests, and retains active feedback while a retry waits", async () => {
    vi.useFakeTimers();
    const calls = [];
    const onCue = vi.fn();
    const request = vi.fn((payload, options) => new Promise((resolve) => calls.push({ payload, options, resolve })));
    const coach = createLiveCoaching({ request, onCue });
    attempt(coach);
    await vi.advanceTimersByTimeAsync(150);
    expect(calls).toHaveLength(1);
    attempt(coach, 1000);
    attempt(coach, 2000);
    await vi.advanceTimersByTimeAsync(150);
    calls[0].options.onEvent(cue("Old cue"));
    expect(onCue).toHaveBeenCalledTimes(1);
    calls[0].resolve();
    await Promise.resolve();
    expect(calls).toHaveLength(2);
    expect(calls[1].payload.marker).toBe(2000);
    calls[1].options.onEvent(cue());
    expect(onCue).toHaveBeenCalledTimes(2);
    coach.suspend();
    expect(calls[1].options.signal.aborted).toBe(true);
    calls[1].options.onEvent(cue("Arrived after pause"));
    expect(onCue).toHaveBeenCalledTimes(2);
    calls[1].resolve();
    coach.close();
  });

  it("ignores partial, local and failed feedback; closes and bounds stalled requests", async () => {
    vi.useFakeTimers();
    let options;
    const onCue = vi.fn();
    const onState = vi.fn();
    const coach = createLiveCoaching({
      onCue,
      onState,
      request: vi.fn((_, next) => {
        options = next;
        return new Promise((resolve) => next.signal.addEventListener("abort", resolve));
      }),
    });
    attempt(coach);
    await vi.advanceTimersByTimeAsync(150);
    options.onEvent({ type: "snapshot", summary: { form_analysis: { status: "ready" } } });
    options.onEvent({ type: "rep_feedback", feedback: { status: "local", summary: "Keep going" } });
    options.onEvent({ type: "rep_feedback", feedback: { status: "error" } });
    expect(onCue).not.toHaveBeenCalled();
    expect(onState).toHaveBeenLastCalledWith({
      status: "coaching_unavailable",
      reason: "feedback_error",
      message: undefined,
    });
    await vi.advanceTimersByTimeAsync(COACHING_TIMEOUT_MS);
    expect(options.signal.aborted).toBe(true);
    coach.close();
    options.onEvent(cue());
    expect(onCue).not.toHaveBeenCalled();
  });

  it("allows slow classification past the old deadline and separates a later cue timeout", async () => {
    vi.useFakeTimers();
    let options;
    const onState = vi.fn();
    const onAssessment = vi.fn();
    const coach = createLiveCoaching({
      onCue() {},
      onState,
      onAssessment,
      request: (_, next) => {
        options = next;
        return new Promise((resolve) => next.signal.addEventListener("abort", resolve));
      },
    });
    attempt(coach);
    await vi.advanceTimersByTimeAsync(150);
    await vi.advanceTimersByTimeAsync(20000);
    expect(options.signal.aborted).toBe(false);
    expect(onState).toHaveBeenLastCalledWith(expect.objectContaining({ status: "checking" }));
    const rep = { rep_index: 0, assessment: { status: "assessed", predicted_correct: true } };
    options.onEvent({ type: "snapshot", summary: { form_analysis: { status: "ready" }, reps: [rep] } });
    expect(onAssessment).toHaveBeenCalledWith(rep);
    await vi.advanceTimersByTimeAsync(COACHING_TIMEOUT_MS);
    expect(options.signal.aborted).toBe(true);
    expect(onState).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: "coaching_unavailable", reason: "coaching_timeout" }),
    );
    expect(onState.mock.calls.some(([state]) => state.status === "unavailable")).toBe(false);
    coach.close();
  });

  it("reports a classification timeout only when no assessment arrives", async () => {
    vi.useFakeTimers();
    const onState = vi.fn();
    const coach = createLiveCoaching({
      onCue() {},
      onState,
      request: (_, next) => new Promise((resolve) => next.signal.addEventListener("abort", resolve)),
    });
    attempt(coach);
    await vi.advanceTimersByTimeAsync(150 + ASSESSMENT_TIMEOUT_MS);
    expect(onState).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: "unavailable", reason: "assessment_timeout" }),
    );
    coach.close();
  });

  it("retries an empty completed response with fresh frames and explains a persistent empty result", async () => {
    vi.useFakeTimers();
    let version = 0;
    const onState = vi.fn();
    const request = vi.fn(async (_, { onEvent }) => {
      onEvent({ type: "snapshot", summary: { reps: [], attempt_status: "awaiting_completed_rep" } });
      onEvent({ type: "complete", summary: {} });
    });
    const coach = createLiveCoaching({ request, onCue() {}, onState });
    coach.submit(() => ({ version: version++ }));
    await vi.advanceTimersByTimeAsync(150);
    expect(request).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1000);
    expect(request.mock.calls.map(([payload]) => payload.version)).toEqual([0, 1, 2]);
    expect(onState).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: "assessment_blocked", reason: "no_completed_rep" }),
    );
    await vi.advanceTimersByTimeAsync(5000);
    expect(request).toHaveBeenCalledTimes(3);
    coach.close();
  });

  it("decodes UTF-8 events split across network chunks and refuses truncated streams", async () => {
    const bytes = new TextEncoder().encode(
      JSON.stringify(cue("Go gently — toward the chair.")) +
        "\n" +
        JSON.stringify({ type: "complete", summary: {} }) +
        "\n",
    );
    const response = new Response(
      new ReadableStream({
        start(controller) {
          for (let i = 0; i < bytes.length; i += 3) controller.enqueue(bytes.slice(i, i + 3));
          controller.close();
        },
      }),
    );
    const events = [];
    await readFeedbackStream(response, (event) => events.push(event));
    expect(events[0].feedback.summary).toContain("—");
    expect(events.at(-1).type).toBe("complete");
    await expect(readFeedbackStream(new Response(JSON.stringify(cue()) + "\n"), () => {})).rejects.toThrow(
      /completion/,
    );
  });

  it("uses the authenticated compressed API and respects sign-out and cancellation", async () => {
    vi.stubEnv("VITE_USE_MOCKS", "false");
    vi.stubEnv("VITE_DEV_TOKEN", "test-token");
    const fetcher = vi.fn(async () => new Response('{"type":"complete","summary":{}}\n'));
    vi.stubGlobal("fetch", fetcher);
    const { streamCoaching, setSignedOutHandler } = await import("@/api/index.js");
    const { saveTokens } = await import("@/auth/tokens.js");
    saveTokens({ accessToken: "test-token" });
    const controller = new AbortController();
    await streamCoaching({ frames: [] }, { signal: controller.signal, onEvent() {} });
    expect(fetcher.mock.calls[0][0]).toBe("/api/coaching");
    expect(fetcher.mock.calls[0][1].headers.Authorization).toBe("Bearer test-token");
    expect(fetcher.mock.calls[0][1].signal).toBe(controller.signal);
    const signedOut = vi.fn();
    setSignedOutHandler(signedOut);
    fetcher.mockResolvedValueOnce(new Response('{"error":"Sign in","code":"signed_out"}', { status: 401 }));
    await expect(streamCoaching({}, { onEvent() {} })).rejects.toMatchObject({ status: 401 });
    expect(signedOut).toHaveBeenCalledOnce();
  });

  it.each([true, false])(
    "records displayed coaching with sound=%s, recovers on retry, and cancels when paused",
    async (soundOn) => {
      vi.useFakeTimers();
      localStorage.setItem("movemint.sound", soundOn ? "on" : "off");
      vi.stubEnv("VITE_USE_MOCKS", "false");
      let options;
      let resolveRequest;
      const stream = vi.fn((_, next) => {
        options = next;
        return new Promise((resolve) => {
          resolveRequest = resolve;
        });
      });
      vi.doMock("@/api/index.js", () => ({
        streamCoaching: stream,
        getSpeechAudio: vi.fn().mockRejectedValue({ code: "speech_off" }),
      }));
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
      const spoken = vi.spyOn(window.speechSynthesis, "speak").mockImplementation((utterance) => utterance.onend());
      const onFinish = vi.fn();
      render(
        <MemoryRouter>
          <LiveSession
            exercise={getExercise("sit_to_stand")}
            target={{ reps: 10 }}
            camera={camera}
            onFinish={onFinish}
            onUnwell={() => {}}
            onManual={() => {}}
            coaching
          />
        </MemoryRouter>,
      );
      await act(() => vi.advanceTimersByTimeAsync(5000));
      const feed = (ms, knee) =>
        act(() => {
          const end = now + ms;
          for (; now < end; now += 33) listener(pose({ knee }), now, {});
        });
      feed(3300, 170);
      feed(500, 135); // shallow: local full-depth counter does not count this
      feed(700, 170);
      await act(() => vi.advanceTimersByTimeAsync(150));
      expect(stream).toHaveBeenCalledOnce();
      expect(stream.mock.calls[0][0]).not.toHaveProperty("reference_session_id"); // references are the clinic baseline
      expect(screen.getByText("0 of 10")).toBeInTheDocument();
      act(() =>
        options.onEvent({
          type: "snapshot",
          summary: {
            form_analysis: { status: "ready" },
            reps: [
              {
                rep_index: 0,
                end_ms: 4000,
                assessment: { status: "assessed", predicted_correct: false, needs_review: true },
              },
            ],
          },
        }),
      );
      expect(screen.getByText("Count paused. Adjust and try again.")).toBeInTheDocument();
      expect(spoken.mock.calls.some(([line]) => /count paused|pausing count/i.test(line.text))).toBe(false);
      act(() => options.onEvent(cue()));
      expect(screen.getByText("Lower back toward the chair comfortably.")).toBeInTheDocument();
      if (soundOn) expect(spoken.mock.calls.at(-1)[0].text).toContain("chair");
      else expect(spoken).not.toHaveBeenCalled();
      expect(spoken.mock.calls.some(([line]) => /count paused|pausing count/i.test(line.text))).toBe(false);
      feed(500, 90);
      feed(700, 170);
      expect(screen.getByText("0 of 10")).toBeInTheDocument();
      expect(screen.getByText("Lower back toward the chair comfortably.")).toBeInTheDocument();
      await act(async () => {
        resolveRequest();
        await vi.advanceTimersByTimeAsync(150);
      });
      expect(stream).toHaveBeenCalledTimes(2);
      act(() =>
        options.onEvent({
          type: "snapshot",
          summary: {
            form_analysis: { status: "ready" },
            reps: [
              {
                rep_index: 1,
                end_ms: 6000,
                assessment: { status: "assessed", predicted_correct: true, needs_review: false },
              },
            ],
          },
        }),
      );
      expect(screen.getByText("1 of 10")).toBeInTheDocument();
      expect(
        screen.queryByText("Count paused until your next movement passes the form check."),
      ).not.toBeInTheDocument();
      act(() => options.onEvent({ type: "rep_feedback", feedback: { status: "error", message: "AI request failed" } }));
      expect(screen.getByText("1 of 10")).toBeInTheDocument();
      expect(screen.getByText("Form tips are off. Only checked reps count.")).toBeInTheDocument();
      expect(screen.queryByText("Count on hold. Form checking is unavailable.")).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: /pause/i }));
      expect(options.signal.aborted).toBe(true);
      fireEvent.click(screen.getByRole("button", { name: /^stop$/i }));
      fireEvent.click(screen.getByRole("button", { name: /yes, stop/i }));
      expect(onFinish.mock.calls[0][0].recording.summary.incomplete[0].cue).toBe(
        "Lower back toward the chair comfortably.",
      );
      vi.doUnmock("../src/api/index.js");
    },
  );
});
