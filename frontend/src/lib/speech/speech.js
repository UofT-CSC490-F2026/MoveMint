// Spoken coaching. Every message the patient sees during a session is also spoken, slowly and
// clearly. Sound can be turned off; text is never removed.
//
// Browser speech is the default, with no regional AWS dependency. Two supported sources:
// 1. Optional server voice (VITE_SPEECH_PROVIDER=server): MP3 clips from POST /api/speech. Same voice on every
//    device. The most recent clips are kept (MAX_CLIPS), and preloadSpeech() fetches a session's lines
//    ahead, so counts and cues play at once. Sign-out drops them all (clearSpeechCache).
// 2. The browser's own voice, the best one it has (see pickVoice). Also the fallback when server speech
//    is enabled but slow, fails or can't play. Coaching never goes silent waiting on the network.

import { getSpeechAudio } from "@/api/index.js";
import { KEYS, getItem, setItem } from "@/lib/storage.js";
import { BROWSER_VOICE, SERVER_SPEECH } from "@/config.js";

// How long a line waits for a clip that isn't ready before the browser voice says it instead.
const CLIP_WAIT_MS = 1200;
// After a clip fails (network, server), use the browser voice for a while rather than waiting each time.
const RETRY_AFTER_MS = 60_000;
const PRELOAD_AT_ONCE = 3;
// Enough for a session's lines; older clips are released, so a long session doesn't keep growing.
const MAX_CLIPS = 50;

export const canSpeak = () => typeof window !== "undefined" && "speechSynthesis" in window;

export function isSoundOn() {
  return getItem(KEYS.sound) !== "off";
}

export function setSoundOn(on) {
  setItem(KEYS.sound, on ? "on" : "off"); // private window: the setting lasts for this page only
  if (!on) stopSpeaking({ cancelled: false }); // muting continues the flow silently; pausing cancels it
}

// ------------------------------------------------------------------------------------- the natural voice

const clips = new Map(); // text -> Promise<object URL | null>
const ready = new Map(); // text -> object URL, once fetched
let generation = 0; // bumped by clearSpeechCache, so a clip fetched for the last person isn't kept
let serverOff = false; // the backend has no voice (or mock mode): for this page's lifetime
let retryAt = 0;

const serverUsable = () =>
  SERVER_SPEECH &&
  !serverOff &&
  Date.now() >= retryAt &&
  typeof URL !== "undefined" &&
  typeof URL.createObjectURL === "function";

/** The clip for `text` (an object URL), fetched once; null if it can't be had right now. */
function clip(text) {
  if (ready.has(text)) return Promise.resolve(ready.get(text));
  if (!serverUsable()) return Promise.resolve(null);
  let pending = clips.get(text);
  if (!pending) {
    const mine = generation;
    pending = getSpeechAudio(text)
      .then((blob) => {
        if (mine !== generation) return null; // signed out while it was fetched
        clips.delete(text);
        const url = URL.createObjectURL(blob);
        keep(text, url);
        return url;
      })
      .catch((error) => {
        clips.delete(text);
        if (error?.code === "speech_off" || error?.status === 404) serverOff = true;
        else retryAt = Date.now() + RETRY_AFTER_MS;
        return null;
      });
    clips.set(text, pending);
  }
  return pending;
}

/** Remember a clip as the most recently used, releasing the oldest beyond MAX_CLIPS. */
function keep(text, url) {
  ready.delete(text);
  ready.set(text, url); // a Map keeps insertion order: the oldest is first
  while (ready.size > MAX_CLIPS) {
    const [oldest, oldUrl] = ready.entries().next().value;
    ready.delete(oldest);
    URL.revokeObjectURL?.(oldUrl);
  }
}

/** Sign-out: stop speaking and release every clip, so the next person on this device starts fresh. */
export function clearSpeechCache() {
  stopSpeaking();
  generation += 1;
  for (const url of ready.values()) URL.revokeObjectURL?.(url);
  ready.clear();
  clips.clear();
}

/** Fetch these lines' clips in the background, so they play straight away when said. */
export function preloadSpeech(texts) {
  // Chrome can populate its voice list asynchronously. Request it during setup, before the first cue.
  if (canSpeak()) window.speechSynthesis.getVoices?.();
  if (!serverUsable()) return;
  const queue = [...new Set(texts.filter(Boolean))].filter((text) => !ready.has(text));
  const next = () => {
    const text = queue.shift();
    if (text !== undefined && serverUsable()) clip(text).then(next);
  };
  for (let i = 0; i < PRELOAD_AT_ONCE; i += 1) next();
}

let player = null; // one audio element, reused
function audioPlayer() {
  if (!player && typeof window.Audio === "function") player = new window.Audio();
  return player;
}

// -------------------------------------------------------------------------------------- the browser voice

// macOS novelty and older "Eloquence" voices: robotic or silly, never for coaching.
const AVOID =
  /\b(Albert|Bad News|Bahh|Bells|Boing|Bubbles|Cellos|Good News|Jester|Organ|Superstar|Trinoids|Whisper|Wobble|Zarvox|Fred|Junior|Ralph|Kathy|Grandma|Grandpa|Rocko|Shelley|Eddy|Flo|Reed|Sandy)\b/i;
// Clear, natural-sounding system voices on Apple devices.
const GOOD_APPLE = /\b(Samantha|Ava|Allison|Susan|Zoe|Evan|Nathan|Tom|Nicky|Karen|Moira|Serena|Daniel)\b/i;

function voiceScore(voice) {
  const name = voice.name ?? "";
  let score = 0;
  if (/Natural/i.test(name))
    score += 100; // Edge's online neural voices: the best a browser has
  else if (/Premium/i.test(name)) score += 90;
  else if (/Enhanced/i.test(name)) score += 80;
  else if (/^Google/i.test(name))
    score += 70; // Chrome's network voices
  else if (GOOD_APPLE.test(name)) score += 40;
  if (voice.lang === "en-CA") score += 15;
  else if (voice.lang === "en-US") score += 10;
  else if (voice.lang === "en-GB") score += 8;
  return score;
}

export function pickVoice(voices = window.speechSynthesis?.getVoices?.() ?? []) {
  const preferred = voices.find((voice) => voice.name === BROWSER_VOICE && voice.lang?.toLowerCase().startsWith("en"));
  if (preferred) return preferred;
  let best = null;
  let bestScore = -1;
  for (const voice of voices) {
    if (!voice.lang?.toLowerCase().startsWith("en") || AVOID.test(voice.name ?? "")) continue;
    const score = voiceScore(voice);
    if (score > bestScore) [best, bestScore] = [voice, score];
  }
  return best;
}

// Chrome sometimes never reports a line finished: it can garbage-collect the utterance, cut off a long
// line after about 15 s, or drop a line spoken straight after cancel(). Callers wait on onEnd (the fall
// check-in listens only after its question), so keep the line referenced. After a conservative duration,
// recover a missing onend when Chrome reports silence, with a hard limit for stuck speaking/pending flags.
let speaking = null;
let cancelBrowser = null;
export const browserLineMs = (text, rate = 1) => 2000 + (text.trim().split(/\s+/).length * 600) / rate;
export const speechLineTimeoutMs = (text) => browserLineMs(text, 0.9) + 3000;

function sayWithBrowser(text, done, onStart) {
  if (!("speechSynthesis" in window)) {
    done();
    return;
  }
  const synth = window.speechSynthesis;
  const utterance = new SpeechSynthesisUtterance(text);
  const voice = pickVoice();
  if (voice) utterance.voice = voice;
  utterance.lang = voice?.lang ?? "en-CA";
  utterance.rate = 0.9; // a little slower than default
  utterance.onstart = onStart;
  let guard = null;
  const finish = () => {
    clearTimeout(guard);
    if (speaking === utterance) {
      speaking = null;
      cancelBrowser = null;
    }
    done();
  };
  utterance.onend = finish;
  utterance.onerror = finish;
  const checkFinished = () => {
    // Wait for slow speech, but recover if Chrome's speaking/pending flags become stuck.
    if (synth.speaking || synth.pending) guard = setTimeout(checkFinished, 1000);
    else finish();
  };
  guard = setTimeout(checkFinished, browserLineMs(text, utterance.rate));
  cancelBrowser = () => {
    clearTimeout(guard);
    utterance.onend = null;
    utterance.onerror = null;
    utterance.onstart = null;
    speaking = null;
    cancelBrowser = null;
  };
  speaking = utterance;
  synth.speak(utterance);
}

// ----------------------------------------------------------------------------------------------- speaking

let turn = 0; // a started or interrupted line invalidates pending clip fetches from the previous one
let finishCurrent = null;
const waiting = [];
let completing = 0; // onEnd can enqueue a continuation before the existing queue is drained

function drainSpeech() {
  if (finishCurrent || completing || !waiting.length) return;
  const next = waiting.shift();
  startLine(next.text, next.options);
}

/** Discard obsolete waiting feedback without interrupting a line already being spoken. */
export function cancelQueuedSpeech(queueKey) {
  const discarded = waiting.filter((line) => line.options.queueKey === queueKey);
  for (let i = waiting.length - 1; i >= 0; i -= 1) {
    if (waiting[i].options.queueKey === queueKey) waiting.splice(i, 1);
  }
  for (const line of discarded) line.options.onEnd?.({ cancelled: true });
}

function playClip(url, text, myTurn, done, onStart) {
  const audio = audioPlayer();
  if (!audio) {
    sayWithBrowser(text, done, onStart);
    return;
  }
  const fallBack = () => {
    if (myTurn === turn) sayWithBrowser(text, done, onStart);
  };
  audio.onended = done;
  audio.onplaying = onStart;
  audio.onerror = fallBack;
  audio.src = url;
  // Some browsers block audio that doesn't follow a tap closely; the browser voice says it instead.
  audio.play()?.catch?.(fallBack);
}

/**
 * Speak a message, replacing anything already being said.
 * `force` speaks even when sound is off (the patient pressed "Read this to me").
 * `urgent` never waits for the network: the natural voice only if its clip is already here.
 * `wait` lets the current line finish. A queueKey keeps only the latest waiting feedback of that kind.
 * onStart runs on the browser's start event or the audio player's playing event, never for discarded/muted lines.
 * onEnd receives { cancelled: true } when interrupted. Screens decide whether their flow is still active.
 */
export function speak(text, { force = false, onEnd, onStart, urgent = false, wait = false, queueKey = null } = {}) {
  if (!canSpeak() || (!force && !isSoundOn())) {
    onEnd?.({ cancelled: false });
    return;
  }
  if (wait && (finishCurrent || completing || waiting.length)) {
    if (queueKey) {
      const previous = waiting.findIndex((line) => line.options.queueKey === queueKey);
      if (previous !== -1) {
        const [replaced] = waiting.splice(previous, 1);
        replaced.options.onEnd?.({ cancelled: true });
      }
    }
    waiting.push({ text, options: { force, onEnd, onStart, urgent, queueKey } });
    drainSpeech();
    return;
  }
  // A cancelled line's callback may enqueue its next step. Keep that continuation behind the replacement.
  completing += 1;
  try {
    stopSpeaking();
    startLine(text, { force, onEnd, onStart, urgent });
  } finally {
    completing -= 1;
    drainSpeech();
  }
}

function startLine(text, { force = false, onEnd, onStart, urgent = false } = {}) {
  if (!canSpeak() || (!force && !isSoundOn())) {
    onEnd?.({ cancelled: false });
    drainSpeech();
    return;
  }
  const myTurn = ++turn;
  let ended = false;
  let recoveryTimer = null;
  let clipTimer = null;
  let started = false;
  const began = () => {
    if (started || ended || myTurn !== turn) return;
    started = true;
    onStart?.();
  };
  const done = (cancelled = false) => {
    if (ended) return;
    ended = true;
    clearTimeout(recoveryTimer);
    clearTimeout(clipTimer);
    if (finishCurrent === done) finishCurrent = null;
    completing += 1;
    try {
      onEnd?.({ cancelled: cancelled === true });
    } finally {
      completing -= 1;
      drainSpeech();
    }
  };
  finishCurrent = done;
  // Bound every transport, including a server clip that stalls without firing ended/error.
  recoveryTimer = setTimeout(() => {
    if (ended || myTurn !== turn) return;
    turn += 1;
    stopPlayback();
    done();
  }, speechLineTimeoutMs(text));

  const url = ready.get(text);
  if (url) {
    keep(text, url);
    playClip(url, text, myTurn, done, began);
    return;
  }
  if (urgent || !serverUsable()) {
    sayWithBrowser(text, done, began);
    if (urgent) clip(text); // ready for next time
    return;
  }
  let waited = false;
  clipTimer = setTimeout(() => {
    waited = true;
    if (myTurn === turn) sayWithBrowser(text, done, began);
  }, CLIP_WAIT_MS);
  clip(text).then((fetched) => {
    if (ended || waited || myTurn !== turn) return;
    clearTimeout(clipTimer);
    if (fetched) playClip(fetched, text, myTurn, done, began);
    else sayWithBrowser(text, done, began);
  });
}

function stopPlayback() {
  cancelBrowser?.();
  if (player) {
    player.onended = null;
    player.onerror = null;
    player.onplaying = null;
    player.pause();
  }
  if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
}

export function stopSpeaking({ cancelled = true } = {}) {
  turn += 1;
  const discarded = cancelled ? waiting.splice(0) : [];
  stopPlayback();
  finishCurrent?.(cancelled);
  for (const line of discarded) line.options.onEnd?.({ cancelled: true });
}
