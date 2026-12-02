// lib/speech/speech.js: the natural voice from /api/speech, and the browser's voice whenever it can't be used.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const spoken = []; // what the browser voice said
const played = []; // clips the natural voice played

class FakeAudio {
  constructor() {
    this.src = "";
  }
  play() {
    played.push(this.src);
    return Promise.resolve();
  }
  pause() {}
}

function voice(name, lang) {
  return { name, lang, localService: true };
}

beforeEach(() => {
  spoken.length = 0;
  played.length = 0;
  vi.spyOn(window.speechSynthesis, "speak").mockImplementation((utterance) => spoken.push(utterance));
  vi.stubGlobal("Audio", FakeAudio);
  URL.createObjectURL = vi.fn((blob) => `blob:${blob.text}`);
});

afterEach(() => {
  delete URL.createObjectURL;
  window.speechSynthesis.speaking = false;
  window.speechSynthesis.pending = false;
});

async function load({ mocks = false, fetch, provider = "server", preferredVoice = "" } = {}) {
  vi.stubEnv("VITE_USE_MOCKS", mocks ? "true" : "false");
  vi.stubEnv("VITE_SPEECH_PROVIDER", provider);
  vi.stubEnv("VITE_BROWSER_VOICE", preferredVoice);
  if (fetch) vi.stubGlobal("fetch", fetch);
  return import("@/lib/speech/speech.js");
}

const clipResponse = (text) => ({ ok: true, status: 200, blob: async () => ({ text }) });
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("the browser voice", () => {
  it.each(["speaking", "pending"])("recovers once when Chrome's %s flag and end event are both stuck", async (flag) => {
    const { speak, speechLineTimeoutMs } = await load({ provider: "browser" });
    vi.useFakeTimers();
    const onEnd = vi.fn();
    const cancel = vi.spyOn(window.speechSynthesis, "cancel");
    speak("Stand still.", { onEnd });
    cancel.mockClear();
    const lateEnd = spoken[0].onend;
    window.speechSynthesis[flag] = true;
    vi.advanceTimersByTime(speechLineTimeoutMs("Stand still.") + 1);
    expect(cancel).toHaveBeenCalledOnce();
    expect(onEnd).toHaveBeenCalledExactlyOnceWith({ cancelled: false });
    lateEnd();
    expect(onEnd).toHaveBeenCalledTimes(1);
  });

  it("preserves queued lines when an end callback adds a waiting continuation", async () => {
    const { speak } = await load({ provider: "browser" });
    speak("First", { onEnd: () => speak("Third", { wait: true }) });
    speak("Second", { wait: true });
    spoken[0].onend();
    expect(spoken.map((line) => line.text)).toEqual(["First", "Second"]);
    spoken[1].onend();
    expect(spoken.map((line) => line.text)).toEqual(["First", "Second", "Third"]);
  });

  it("muting completes active and waiting steps silently instead of cancelling them", async () => {
    const { speak, setSoundOn } = await load({ provider: "browser" });
    const firstEnd = vi.fn();
    const secondEnd = vi.fn();
    const secondStart = vi.fn();
    speak("First", { onEnd: firstEnd });
    speak("Second", { wait: true, onEnd: secondEnd, onStart: secondStart });
    setSoundOn(false);
    expect(firstEnd).toHaveBeenCalledExactlyOnceWith({ cancelled: false });
    expect(secondEnd).toHaveBeenCalledExactlyOnceWith({ cancelled: false });
    expect(secondStart).not.toHaveBeenCalled();
    expect(spoken.map((line) => line.text)).toEqual(["First"]);
  });

  it("records playback only when it starts and keeps corrections separate from rep counts", async () => {
    const { speak } = await load({ provider: "browser" });
    const discarded = vi.fn();
    const correction = vi.fn();
    speak("Begin");
    speak("Old correction", { wait: true, queueKey: "correction", onStart: discarded });
    speak("New correction", { wait: true, queueKey: "correction", onStart: correction });
    speak("1", { wait: true, queueKey: "rep" });
    spoken[0].onend();
    expect(correction).not.toHaveBeenCalled();
    spoken[1].onstart();
    expect(correction).toHaveBeenCalledOnce();
    expect(discarded).not.toHaveBeenCalled();
    spoken[1].onend();
    expect(spoken.map((line) => line.text)).toEqual(["Begin", "New correction", "1"]);
  });
  it("uses browser-only speech without calling AWS, even with the real API enabled", async () => {
    const fetch = vi.fn();
    const { speak, preloadSpeech } = await load({ provider: "browser", fetch });
    preloadSpeech(["Stand still."]);
    speak("Stand still.");
    expect(spoken[0].text).toBe("Stand still.");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("uses the configured Chrome voice when available and falls back when it is missing", async () => {
    const { pickVoice } = await load({ preferredVoice: "Google UK English Female" });
    const us = voice("Google US English", "en-US");
    const uk = voice("Google UK English Female", "en-GB");
    expect(pickVoice([us, uk])).toBe(uk);
    expect(pickVoice([us])).toBe(us);
  });

  it("lets a prompt finish and keeps only the latest waiting rep count", async () => {
    const { speak } = await load({ provider: "browser" });
    speak("Now begin your exercise.");
    speak("1", { wait: true, queueKey: "rep" });
    speak("2", { wait: true, queueKey: "rep" });
    expect(spoken.map((line) => line.text)).toEqual(["Now begin your exercise."]);
    spoken[0].onend();
    expect(spoken.map((line) => line.text)).toEqual(["Now begin your exercise.", "2"]);
  });

  it("safety speech interrupts immediately and discards waiting routine speech", async () => {
    const { speak } = await load({ provider: "browser" });
    const ended = vi.fn();
    speak("Stand still.", { onEnd: ended });
    speak("Now begin.", { wait: true });
    speak("Are you okay?", { urgent: true });
    expect(ended).toHaveBeenCalledWith({ cancelled: true });
    spoken.at(-1).onend();
    expect(spoken.map((line) => line.text)).toEqual(["Stand still.", "Are you okay?"]);
  });

  it("does not advance at the estimated duration while Chrome is still speaking", async () => {
    const { speak, browserLineMs, stopSpeaking } = await load({ provider: "browser" });
    vi.useFakeTimers();
    const onEnd = vi.fn();
    speak("Stand still.", { onEnd });
    window.speechSynthesis.speaking = true;
    vi.advanceTimersByTime(browserLineMs("Stand still.", 0.9) + 2000);
    expect(onEnd).not.toHaveBeenCalled();
    window.speechSynthesis.speaking = false;
    spoken[0].onend();
    expect(onEnd).toHaveBeenCalledWith({ cancelled: false });
    stopSpeaking();
  });

  it("prefers natural and enhanced voices, and never the novelty ones", async () => {
    const { pickVoice } = await load({ mocks: true });
    const voices = [
      voice("Fred", "en-US"),
      voice("Zarvox", "en-US"),
      voice("Alex", "en-US"),
      voice("Google US English", "en-US"),
      voice("Microsoft Clara Online (Natural) - English (Canada)", "en-CA"),
      voice("Amélie", "fr-CA"),
    ];
    expect(pickVoice(voices).name).toMatch(/Clara/);
    expect(pickVoice(voices.slice(0, 4)).name).toBe("Google US English");
    expect(pickVoice([voice("Samantha", "en-US"), voice("Alex", "en-US")]).name).toBe("Samantha");
    expect(pickVoice([voice("Fred", "en-US"), voice("Amélie", "fr-CA")])).toBeNull();
  });

  it("is used in mock mode, without asking the server", async () => {
    const fetch = vi.fn();
    const { speak } = await load({ mocks: true, fetch });
    speak("Hold.");
    await flush();
    expect(spoken.map((u) => u.text)).toEqual(["Hold."]);
    expect(spoken[0].rate).toBe(0.9);
    expect(fetch).not.toHaveBeenCalled();
  });
  it("still reports a line finished when the browser never does (Chrome's lost onend)", async () => {
    const { speak, browserLineMs } = await load({ mocks: true });
    vi.useFakeTimers();
    const onEnd = vi.fn();
    speak("Are you okay? Say I'm okay, or say help.", { onEnd });
    vi.advanceTimersByTime(4000); // still plausibly talking
    expect(onEnd).not.toHaveBeenCalled();
    vi.advanceTimersByTime(browserLineMs("Are you okay? Say I'm okay, or say help.", 0.9));
    expect(onEnd).toHaveBeenCalledTimes(1);
    spoken[0].onend(); // the browser's own report, late: no second call
    expect(onEnd).toHaveBeenCalledTimes(1);
  });
});

describe("the natural voice", () => {
  it("recovers a stalled server clip, stops playback, and ignores its late end event", async () => {
    const fetch = vi.fn(async (path, { body }) => clipResponse(JSON.parse(body).text));
    const audio = new FakeAudio();
    const pause = vi.spyOn(audio, "pause");
    vi.stubGlobal("Audio", function () {
      return audio;
    });
    const { speak, preloadSpeech, speechLineTimeoutMs } = await load({ fetch });
    preloadSpeech(["First", "Second"]);
    await flush();
    vi.useFakeTimers();
    const firstEnd = vi.fn();
    const secondEnd = vi.fn();
    speak("First", { onEnd: firstEnd });
    const lateEnd = audio.onended;
    speak("Second", { wait: true, onEnd: secondEnd });
    vi.advanceTimersByTime(speechLineTimeoutMs("First") + 1);
    expect(pause).toHaveBeenCalled();
    expect(firstEnd).toHaveBeenCalledExactlyOnceWith({ cancelled: false });
    expect(played).toEqual(["blob:First", "blob:Second"]);
    lateEnd();
    expect(secondEnd).not.toHaveBeenCalled();
    audio.onended();
    expect(secondEnd).toHaveBeenCalledOnce();
  });

  it("plays the server's clip, and asks for each line only once", async () => {
    const fetch = vi.fn(async (path, { body }) => clipResponse(JSON.parse(body).text));
    const { speak } = await load({ fetch });
    speak("Rest for a moment.");
    await flush();
    expect(played).toEqual(["blob:Rest for a moment."]);
    expect(spoken).toEqual([]);
    expect(fetch).toHaveBeenCalledWith("/api/speech", expect.objectContaining({ method: "POST" }));

    speak("Rest for a moment.");
    expect(played).toHaveLength(2); // straight away: already here
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("falls back to the browser voice when the server's voice is off, and stops asking", async () => {
    const fetch = vi.fn(async () => ({ ok: false, status: 503, json: async () => ({ code: "speech_off" }) }));
    const { speak } = await load({ fetch });
    speak("Hold.");
    await flush();
    await flush();
    speak("Done.");
    await flush();
    expect(spoken.map((u) => u.text)).toEqual(["Hold.", "Done."]);
    expect(played).toEqual([]);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("doesn't wait long: a slow clip is said by the browser voice instead", async () => {
    vi.useFakeTimers();
    const fetch = vi.fn(() => new Promise(() => {})); // never answers
    const { speak } = await load({ fetch });
    speak("Stand still for a moment");
    expect(spoken).toEqual([]);
    await vi.advanceTimersByTimeAsync(1300);
    expect(spoken.map((u) => u.text)).toEqual(["Stand still for a moment"]);
  });

  it("urgent lines never wait: the browser voice now, the clip ready for next time", async () => {
    const fetch = vi.fn(async (path, { body }) => clipResponse(JSON.parse(body).text));
    const { speak } = await load({ fetch });
    speak("3", { urgent: true });
    expect(spoken.map((u) => u.text)).toEqual(["3"]);
    await flush();
    speak("3", { urgent: true });
    expect(played).toEqual(["blob:3"]);
  });

  it("preloads a session's lines so they play at once", async () => {
    const fetch = vi.fn(async (path, { body }) => clipResponse(JSON.parse(body).text));
    const { preloadSpeech, speak } = await load({ fetch });
    preloadSpeech(["1", "2", "2", "3", "4", "5"]);
    for (let i = 0; i < 5; i += 1) await flush();
    expect(fetch).toHaveBeenCalledTimes(5);
    speak("4", { urgent: true });
    expect(played).toEqual(["blob:4"]);
    expect(spoken).toEqual([]);
  });

  it("a newer line replaces one still waiting for its clip", async () => {
    let answer;
    const fetch = vi.fn((path, { body }) => {
      const { text } = JSON.parse(body);
      return text === "first"
        ? new Promise((resolve) => {
            answer = () => resolve(clipResponse(text));
          })
        : Promise.resolve(clipResponse(text));
    });
    const { speak } = await load({ fetch });
    const onEnd = vi.fn();
    speak("first", { onEnd });
    await flush();
    speak("second");
    expect(onEnd).toHaveBeenCalledTimes(1); // like the browser voice when a line is cut off
    await flush();
    answer();
    await flush();
    expect(played).toEqual(["blob:second"]);
  });

  it("stays quiet when sound is off, unless asked to read aloud", async () => {
    const fetch = vi.fn(async (path, { body }) => clipResponse(JSON.parse(body).text));
    const { setSoundOn, speak } = await load({ fetch });
    setSoundOn(false);
    const onEnd = vi.fn();
    speak("Hold.", { onEnd });
    expect(onEnd).toHaveBeenCalled();
    expect(fetch).not.toHaveBeenCalled();
    speak("Read me", { force: true });
    await flush();
    expect(played).toEqual(["blob:Read me"]);
  });
});
