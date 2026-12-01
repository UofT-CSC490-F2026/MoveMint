// @ts-check
/**
 * Everything MoveMint keeps in this browser, listed in one place, and the only code that touches
 * localStorage or sessionStorage (apart from the mock API's own data in mock mode).
 *
 * Shared devices are common for older adults, so anything about the signed-in person is marked
 * `personal` and goes at sign-out (clearPersonalData, called by AuthContext). Storage can be missing or
 * throw (private windows, blocked site data): every read falls back and every write is best effort.
 *
 * session: this tab only, gone when the browser closes. local: stays on this device.
 */

/** @typedef {{ name: string, area: "session" | "local", personal: boolean }} StorageKey */

/** @type {Record<string, StorageKey>} */
export const KEYS = {
  // The sign-in tokens (auth/tokens.js). Cleared by the provider's signOut().
  auth: { name: "movemint.auth", area: "session", personal: true },
  // Dev sign-in only: "signed out in this tab", so the dev token isn't used again until Sign in.
  devSignedOut: { name: "movemint.devSignedOut", area: "session", personal: false },
  // An emailed invite code waiting while they sign in (lib/invite.js). Kept: it's for whoever opened the link.
  invite: { name: "movemint.invite", area: "session", personal: false },
  // A new clinician's "check your details" step, shown once (ClinicianInvite.jsx).
  clinicianFirstRun: { name: "movemint.clinicianFirstRun", area: "session", personal: true },
  // Text size, colours and on-screen words (lib/display.js). Kept: the account's choice is applied at
  // every sign-in anyway, and a larger text size helps whoever signs in next.
  display: { name: "movemint.display", area: "local", personal: false },
  // Coaching sound on or off (lib/speech/speech.js).
  sound: { name: "movemint.sound", area: "local", personal: true },
  // The "you can change this screen in Settings" tip, shown once (CameraSetup.jsx).
  screenSettingsTip: { name: "movemint.tip.screenSettings", area: "local", personal: true },
  // The plan change they pressed "Got it" on (Today.jsx).
  planChangeSeen: { name: "movemint.planChangeSeen", area: "local", personal: true },
  // Mock mode's fake accounts (mocks/accountStore.js). Not personal: it's the fake backend.
  mockAccounts: { name: "movemint.mock.accounts", area: "session", personal: false },
};

/** @param {StorageKey} key */
function area(key) {
  try {
    return key.area === "local" ? window.localStorage : window.sessionStorage;
  } catch {
    return null;
  }
}

/** The stored string, or null when there's none or storage can't be read. @param {StorageKey} key */
export function getItem(key) {
  try {
    return area(key)?.getItem(key.name) ?? null;
  } catch {
    return null;
  }
}

/** @param {StorageKey} key @param {string} value */
export function setItem(key, value) {
  try {
    area(key)?.setItem(key.name, value);
  } catch {
    // storage unavailable or full: the value lasts for this page only
  }
}

/** @param {StorageKey} key */
export function removeItem(key) {
  try {
    area(key)?.removeItem(key.name);
  } catch {
    // ignore
  }
}

/** The stored JSON value, or `fallback` when there's none or it can't be read. @param {StorageKey} key */
export function getJSON(key, fallback = null) {
  const saved = getItem(key);
  if (saved === null) return fallback;
  try {
    return JSON.parse(saved) ?? fallback;
  } catch {
    return fallback;
  }
}

/** @param {StorageKey} key @param {unknown} value */
export function setJSON(key, value) {
  setItem(key, JSON.stringify(value));
}

/** Sign-out: forget everything about the person who was signed in on this device. */
export function clearPersonalData() {
  for (const key of Object.values(KEYS)) if (key.personal) removeItem(key);
}
