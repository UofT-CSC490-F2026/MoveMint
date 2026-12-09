// @ts-check
/**
 * The app's build settings, read in one place: VITE_* values from frontend/.env.local or the build's
 * environment (see .env.example).
 *
 * Each one is read as `import.meta.env.NAME`, never through the whole `import.meta.env` object: Vite would
 * then copy every VITE_* value into the bundle, a developer's sign-in token included.
 */

/** Fake data in the browser (the default), or the real backend when VITE_USE_MOCKS=false. */
export const USE_MOCKS = import.meta.env.VITE_USE_MOCKS !== "false";

/** Demo: learn a fresh movement baseline in each patient camera recording. */
export const DEMO_SELF_BASELINE = import.meta.env.VITE_DEMO_SELF_BASELINE !== "false";

/** Browser speech works without a regional AWS voice service. Server clips are opt-in. */
export const SERVER_SPEECH = import.meta.env.VITE_SPEECH_PROVIDER === "server";
export const BROWSER_VOICE = import.meta.env.VITE_BROWSER_VOICE || null;

/** Delay after a rejected assessment before a missing-cue retry prompt (milliseconds). */
const retryDelay = Number(import.meta.env.VITE_COACHING_RETRY_MS);
export const COACHING_RETRY_MS = Number.isFinite(retryDelay) && retryDelay > 0 ? retryDelay : 4000;

/** Signed out after this many minutes without use (VITE_IDLE_MINUTES, for trying it out quickly). */
export const IDLE_MINUTES = Number(import.meta.env.VITE_IDLE_MINUTES) || 15;

/** The installed @mediapipe/tasks-vision (vite.config.js reads it from its package.json). */
export const TASKS_VISION_VERSION = import.meta.env.VITE_TASKS_VISION_VERSION || "unknown";

/** Cognito sign-in. Both are public (they're in every Cognito app's page). */
export const COGNITO_REGION = import.meta.env.VITE_COGNITO_REGION || null;
export const COGNITO_CLIENT_ID = import.meta.env.VITE_COGNITO_CLIENT_ID || null;

/**
 * Whether to show "Create a free account" with Cognito (VITE_OFFER_FREE_ACCOUNTS=true). Off by default. The
 * deploy fills it from `terraform output app` (offer_free_accounts: on when sign-up is open, or for an
 * invite-only demo where only the allowlist gets past the email step). It doesn't open sign-up: the user pool's
 * pre sign-up Lambda (app_open_sign_up) decides who gets a login. Mock sign-in always offers it.
 */
export const OFFER_FREE_ACCOUNTS = import.meta.env.VITE_OFFER_FREE_ACCOUNTS === "true";

/**
 * Developer-only: `npm run dev` and the tests. A production build gets null and false, so the dev token
 * and the debug switches (?debugFall=1) aren't in it, even when frontend/.env.local sets them.
 */
export const DEV_TOKEN = import.meta.env.DEV ? import.meta.env.VITE_DEV_TOKEN || null : null;
export const DEV_ID_TOKEN = import.meta.env.DEV ? import.meta.env.VITE_DEV_ID_TOKEN || null : null;
export const DEBUG_SWITCHES = Boolean(import.meta.env.DEV);
