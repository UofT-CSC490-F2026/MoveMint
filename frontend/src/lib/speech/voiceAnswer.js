// Spoken answers to the fall check-in ("I'm okay" / "help"), with the browser's speech recognition.
// Only used while the check-in is on screen. Where the browser has none (Firefox), or the microphone
// is blocked, the buttons and the timer still work and nothing else changes.
//
// Chrome and Edge send the audio to the browser maker's speech service to turn it into words; Safari
// may do so too. Nothing is recorded or sent to MoveMint.

const Recognition = () =>
  typeof window === "undefined" ? null : (window.SpeechRecognition ?? window.webkitSpeechRecognition ?? null);

export const canListen = () => Boolean(Recognition());

// "Not okay" and anything asking for help win over "okay": a false "help" only sends a report,
// a false "okay" could leave someone on the floor.
const HELP =
  /\b(help|not (?:ok|okay|o\.k\.|fine|alright|all right)|hurt|fallen|can'?t get up|ambulance|emergency|no)\b/i;
const OKAY = /\b(ok|okay|o\.k\.|fine|alright|all right|i'?m good|yes)\b/i;

/** "okay", "help" or null for what someone said. */
export function answerFrom(transcript) {
  const text = transcript.toLowerCase().replace(/[’]/g, "'");
  if (HELP.test(text)) return "help";
  if (OKAY.test(text)) return "okay";
  return null;
}

/**
 * Ask for the microphone ahead of time, from a button press, so the browser's permission prompt
 * doesn't appear for the first time while someone may be on the floor. Never throws.
 */
export async function primeMicrophone() {
  if (!canListen() || !navigator.mediaDevices?.getUserMedia) return false;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    for (const track of stream.getTracks()) track.stop();
    return true;
  } catch {
    return false;
  }
}

/**
 * Listen until stopped. onAnswer("okay" | "help") for each recognised answer; onState("listening" |
 * "paused" | "unavailable"). pause() while the app itself is talking (so it can't hear its own
 * "say I'm okay") and resume() after. Returns { pause, resume, stop }.
 * onHeard(): someone is talking (any speech, answer or not), so the app can wait before talking again.
 * log(...): what was heard and how recognition is going, for the ?debugFall=1 console; off by default.
 */
export function listenForAnswer({ onAnswer, onState = () => {}, onHeard = () => {}, lang, log = null } = {}) {
  const say = (...args) => log?.("[voice]", ...args);
  const Impl = Recognition();
  if (!Impl) {
    say("unavailable: this browser has no speech recognition");
    onState("unavailable");
    return { pause() {}, resume() {}, stop() {} };
  }
  let recognition = null;
  let wanted = false; // listening unless paused or stopped
  let stopped = false;
  let restartTimer = null;

  const start = () => {
    if (stopped || !wanted || recognition) return;
    const r = new Impl();
    r.lang = lang ?? (typeof navigator !== "undefined" ? navigator.language : "en-US") ?? "en-US";
    r.continuous = true;
    r.interimResults = true;
    r.maxAlternatives = 3;
    r.onresult = (event) => {
      const ignored = r !== recognition || !wanted; // heard while paused (our own voice): ignore
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const heard = Array.from(
          result,
          (a) => `"${a.transcript ?? ""}"${a.confidence ? ` ${a.confidence.toFixed(2)}` : ""}`,
        );
        const answer = ignored
          ? null
          : (Array.from(result)
              .map((a) => answerFrom(a.transcript ?? ""))
              .find(Boolean) ?? null);
        say(
          ignored ? "heard (ignored, app talking)" : "heard",
          result.isFinal ? "final" : "interim",
          heard.join(" | "),
          answer ? `-> ${answer}` : "-> no answer",
        );
        if (answer) {
          onAnswer(answer);
          return;
        }
        if (!ignored) onHeard();
      }
    };
    r.onspeechstart = () => {
      say("speech started");
      if (r === recognition && wanted) onHeard();
    };
    r.onerror = (event) => {
      say("error", event.error, event.message ?? "");
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        stopped = true;
        onState("unavailable");
      }
    };
    // Recognition ends by itself after a silence: start again while still wanted.
    r.onend = () => {
      if (r !== recognition) return;
      say("ended", !stopped && wanted ? "(restarting)" : "");
      recognition = null;
      if (!stopped && wanted) restartTimer = setTimeout(start, 250);
    };
    recognition = r;
    try {
      r.start();
      say("listening", r.lang);
      onState("listening");
    } catch (error) {
      say("could not start", error?.message ?? error);
      recognition = null;
      stopped = true;
      onState("unavailable");
    }
  };
  const halt = () => {
    clearTimeout(restartTimer);
    const r = recognition;
    recognition = null;
    try {
      r?.abort();
    } catch {
      // already ended
    }
  };

  return {
    pause() {
      if (wanted) say("paused while the app talks");
      wanted = false;
      halt();
      if (!stopped) onState("paused");
    },
    resume() {
      if (stopped) return;
      wanted = true;
      // A moment for the speaker's echo to die away.
      clearTimeout(restartTimer);
      restartTimer = setTimeout(start, 300);
    },
    stop() {
      stopped = true;
      wanted = false;
      halt();
    },
  };
}
