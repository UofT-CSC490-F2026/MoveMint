// The one place screens get data from. Each function is either mocked (the backend has no
// endpoint yet) or real (calls /api). Swap a function to real when its endpoint exists.
import { TODAY_STATES } from "../mocks/today.js";

const USE_MOCKS = import.meta.env.VITE_USE_MOCKS !== "false";
const MOCK_DELAY_MS = 300;

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** Today's plan for the signed-in patient. Mocked: no plans endpoint exists yet. */
export async function getToday() {
  await wait(MOCK_DELAY_MS);
  const requested = new URLSearchParams(window.location.search).get("state");
  if (requested === "error") throw new Error("Mock network error");
  return structuredClone(TODAY_STATES[requested] ?? TODAY_STATES.inProgress);
}

/**
 * Upload one recorded session (payload_version "1", built by pose.js).
 * Real endpoint: POST /api/sessions on the demo backend.
 */
export async function uploadSession(payload) {
  if (USE_MOCKS) {
    await wait(MOCK_DELAY_MS);
    return { session_id: payload.session_id, reps: [], calibration: { calibration_status: "ok" } };
  }
  const response = await fetch("/api/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error ?? `Upload failed (${response.status})`);
  return body;
}
