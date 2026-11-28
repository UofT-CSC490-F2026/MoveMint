// Display settings: text size and colours. Kept on this device (localStorage), applied to <html> before
// the app draws, so pages never flash at the wrong size. Everything is sized in rem, so a bigger root size
// scales the whole layout evenly (like browser zoom), and the browser's own text-size setting still counts.
//
//   html[data-text-size="large" | "largest"]   112.5% / 125% of the browser's text size
//   html[data-contrast="high"]                 the high-contrast colours in index.css
// With no saved choice, colours follow the computer's "increase contrast" setting (prefers-contrast: more).

const KEY = "movemint.display";
export const TEXT_SIZES = ["standard", "large", "largest"];
export const CONTRASTS = ["standard", "high"];
const DEFAULTS = { textSize: "standard", contrast: null }; // contrast null = follow the computer

export function readDisplay() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? "{}");
    return {
      textSize: TEXT_SIZES.includes(saved.textSize) ? saved.textSize : DEFAULTS.textSize,
      contrast: CONTRASTS.includes(saved.contrast) ? saved.contrast : DEFAULTS.contrast,
    };
  } catch {
    return { ...DEFAULTS };
  }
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
 * An account with nothing chosen keeps this device's settings.
 */
export function adoptAccountDisplay(display) {
  if (!display || (!display.textSize && !display.contrast)) return;
  saveDisplay({
    textSize: TEXT_SIZES.includes(display.textSize) ? display.textSize : "standard",
    contrast: CONTRASTS.includes(display.contrast) ? display.contrast : null,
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
