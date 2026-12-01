// @ts-check
// Where the signed-in user's tokens live: sessionStorage, so they go when the browser closes and never
// appear in a URL. Shared health devices are common, so we don't keep people signed in for days.
import { KEYS, getJSON, removeItem, setJSON } from "@/lib/storage.js";

const REFRESH_MARGIN_MS = 60_000;

let memory;
let refresher = null;

function read() {
  if (memory === undefined) memory = getJSON(KEYS.auth);
  return memory;
}

/** tokens: { accessToken, idToken?, refreshToken?, expiresAt? (ms), email? }. The ID token (Cognito only) carries
 * the verified email; the API asks for it only when redeeming an emailed invite (X-Id-Token). */
export function saveTokens(tokens) {
  memory = tokens;
  setJSON(KEYS.auth, tokens); // when storage is unavailable, they're kept in memory only
}

export function clearTokens() {
  memory = null;
  removeItem(KEYS.auth);
}

export function hasTokens() {
  return Boolean(read()?.accessToken);
}

export function signedInEmail() {
  return read()?.email ?? null;
}

/** After their email changes (and is confirmed), so it shows, and signing in again, use the new one. */
export function setSignedInEmail(email) {
  const tokens = read();
  if (tokens) saveTokens({ ...tokens, email });
}

/** The ID token, renewed with the access token. null when signed out or the provider has none (mock, dev). */
export async function getIdToken() {
  await getAccessToken();
  return read()?.idToken ?? null;
}

/** The sign-in provider that can renew tokens (Cognito) registers how. */
export function setRefresher(fn) {
  refresher = fn;
}

/** A current access token, renewed first if it is about to run out. null when signed out. */
export async function getAccessToken() {
  const tokens = read();
  if (!tokens?.accessToken) return null;
  if (!tokens.expiresAt || tokens.expiresAt - Date.now() > REFRESH_MARGIN_MS) return tokens.accessToken;
  if (!tokens.refreshToken || !refresher) return tokens.accessToken; // the API will say "expired"
  try {
    const renewed = await refresher(tokens);
    saveTokens(renewed);
    return renewed.accessToken;
  } catch {
    clearTokens();
    return null;
  }
}
