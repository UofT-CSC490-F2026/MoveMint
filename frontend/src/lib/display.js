// @ts-check
// Display settings: text size, colours and words on screen during camera exercises. Kept on this device (localStorage),
// applied to <html> before the app draws, so pages never flash at the wrong size. Everything is sized in rem, so a bigger root size
// scales the whole layout evenly (like browser zoom), and the browser's own text-size setting still counts.
//
//   html[data-text-size="large" | "largest"]   112.5% / 125% of the browser's text size
//   html[data-contrast="high"]                 the high-contrast colours in index.css
// With no saved choice, colours follow the computer's "increase contrast" setting (prefers-contrast: more).
//
// captions: whether the camera exercise shows its spoken coaching as words on screen (LiveSession.jsx).
//   null = not chosen: shown. false = hidden, but only while sound is on (effectiveCaptions), and safety
//   words ("I can't see you", "Keep both hands up to stop") always show. The count is always shown.
// skeleton, outline: the camera view's lines over the joints and its body outline (where to stand).
//   null = not chosen: shown (showSkeleton, showOutline). false = hidden. Each is its own choice.
import { KEYS, getJSON, setJSON } from "@/lib/storage.js";

export const TEXT_SIZES = ["standard", "large", "largest"];
export const CONTRASTS = ["standard", "high"];
const DEFAULTS = { textSize: "standard", contrast: null, captions: null, skeleton: null, outline: null }; // null = not chosen
const isChosen = (value) => value === true || value === false;
// The camera exercise's on/off choices: each is adopted from the account on its own (adoptAccountDisplay).
const CAMERA_CHOICES = ["captions", "skeleton", "outline"];

export function readDisplay() {
  const saved = getJSON(KEYS.display, {});
  return {
    textSize: TEXT_SIZES.includes(saved.textSize) ? saved.textSize : DEFAULTS.textSize,
    contrast: CONTRASTS.includes(saved.contrast) ? saved.contrast : DEFAULTS.contrast,
    ...Object.fromEntries(CAMERA_CHOICES.map((name) => [name, isChosen(saved[name]) ? saved[name] : DEFAULTS[name]])),
  };
}

/** Whether the camera view draws the skeleton over the joints: unless they chose to hide it. */
export const showSkeleton = (settings) => settings.skeleton !== false;
/** Whether the camera view draws the body outline (where to stand): unless they chose to hide it. */
export const showOutline = (settings) => settings.outline !== false;

/**
 * Whether the camera exercise shows its words on screen. Hidden only when they chose that AND sound is on:
 * with sound off, the words are the only feedback, so they always show.
 */
export function effectiveCaptions(settings, soundOn) {
  return settings.captions !== false || !soundOn;
}

/** The contrast actually in use: the saved choice, else the computer's setting. */
export function effectiveContrast(settings) {
  if (settings.contrast) return settings.contrast;
  try {
    return window.matchMedia?.("(prefers-contrast: more)").matches ? "high" : "standard";
  } catch {
    return "standard";
  }
}

export function applyDisplay(settings, root = document.documentElement) {
  if (settings.textSize === "standard") delete root.dataset.textSize;
  else root.dataset.textSize = settings.textSize;
  if (effectiveContrast(settings) === "high") root.dataset.contrast = "high";
  else delete root.dataset.contrast;
}

/**
 * At sign-in: the account's choices (GET /api/me display) win, so they follow the person to any device.
 * An account with nothing chosen keeps this device's settings. The camera choices (captions, skeleton,
 * outline) are each taken on their own: an account that has chosen text size but not captions keeps this
 * device's captions. (An old cameraLayout value is ignored: there is one camera view now.)
 */
export function adoptAccountDisplay(display) {
  if (!display) return;
  const device = readDisplay();
  const camera = Object.fromEntries(
    CAMERA_CHOICES.map((name) => [name, isChosen(display[name]) ? display[name] : device[name]]),
  );
  if (!display.textSize && !display.contrast) {
    if (CAMERA_CHOICES.some((name) => camera[name] !== device[name])) saveDisplay({ ...device, ...camera });
    return;
  }
  saveDisplay({
    textSize: TEXT_SIZES.includes(display.textSize) ? display.textSize : "standard",
    contrast: CONTRASTS.includes(display.contrast) ? display.contrast : null,
    ...camera,
  });
}

export function saveDisplay(settings) {
  setJSON(KEYS.display, settings); // private browsing: still applied for this visit
  applyDisplay(settings);
}
