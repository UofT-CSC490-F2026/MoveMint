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

const KEY = "movemint.display";
export const TEXT_SIZES = ["standard", "large", "largest"];
export const CONTRASTS = ["standard", "high"];
const DEFAULTS = { textSize: "standard", contrast: null, captions: null }; // null = not chosen
const isCaptions = (value) => value === true || value === false;

export function readDisplay() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? "{}");
    return {
      textSize: TEXT_SIZES.includes(saved.textSize) ? saved.textSize : DEFAULTS.textSize,
      contrast: CONTRASTS.includes(saved.contrast) ? saved.contrast : DEFAULTS.contrast,
      captions: isCaptions(saved.captions) ? saved.captions : DEFAULTS.captions,
    };
  } catch {
    return { ...DEFAULTS };
  }
}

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
 * An account with nothing chosen keeps this device's settings. Captions are taken on their own: an
 * account that has chosen text size but not captions keeps this device's choice. (An old cameraLayout
 * value is ignored: there is one camera view now.)
 */
export function adoptAccountDisplay(display) {
  if (!display) return;
  const device = readDisplay();
  const captions = isCaptions(display.captions) ? display.captions : device.captions;
  if (!display.textSize && !display.contrast) {
    if (captions !== device.captions) saveDisplay({ ...device, captions });
    return;
  }
  saveDisplay({
    textSize: TEXT_SIZES.includes(display.textSize) ? display.textSize : "standard",
    contrast: CONTRASTS.includes(display.contrast) ? display.contrast : null,
    captions,
  });
}

export function saveDisplay(settings) {
  try {
    localStorage.setItem(KEY, JSON.stringify(settings));
  } catch {
    // private browsing: still applied for this visit
  }
  applyDisplay(settings);
}
