// Spoken coaching. Every message the patient sees during a session is also spoken, slowly and
// clearly, through the browser's text-to-speech. Sound can be turned off; text is never removed.

const SOUND_KEY = "movemint.sound";

export const canSpeak = () => typeof window !== "undefined" && "speechSynthesis" in window;

export function isSoundOn() {
  try {
    return localStorage.getItem(SOUND_KEY) !== "off";
  } catch {
    return true;
  }
}

export function setSoundOn(on) {
  try {
    localStorage.setItem(SOUND_KEY, on ? "on" : "off");
  } catch {
    // storage unavailable (private window): the setting lasts for this page only
  }
  if (!on) stopSpeaking();
}

function pickVoice() {
  const voices = window.speechSynthesis.getVoices();
  return (
    voices.find((v) => v.lang === "en-CA") ??
    voices.find((v) => v.lang?.startsWith("en") && v.localService) ??
    voices.find((v) => v.lang?.startsWith("en")) ??
    null
  );
}

/**
 * Speak a message, replacing anything already being said.
 * `force` speaks even when sound is off (the patient pressed "Read this to me").
 */
export function speak(text, { force = false, onEnd } = {}) {
  if (!canSpeak() || (!force && !isSoundOn())) {
    onEnd?.();
    return;
  }
  const synth = window.speechSynthesis;
  synth.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  const voice = pickVoice();
  if (voice) utterance.voice = voice;
  utterance.lang = voice?.lang ?? "en-CA";
  utterance.rate = 0.9; // a little slower than default
  utterance.onend = () => onEnd?.();
  utterance.onerror = () => onEnd?.();
  synth.speak(utterance);
}

export function stopSpeaking() {
  if (canSpeak()) window.speechSynthesis.cancel();
}
