// @ts-check
// Landmark uploads that didn't go through (no connection, server busy), tried again later.
//
// Kept in memory only: a recording is several MB, too big for sessionStorage, so one still waiting
// when the tab closes is lost. The patient's count and session summary are never lost: they're saved
// with the result. A recording that arrives later is linked to its result by the server (recordingId).
import { ApiError, uploadSession } from "@/api/index.js";

const MAX_TRIES = 3;
const pending = new Map(); // session_id -> { payload, tries }

/** Worth trying again: no answer, a timeout, or a server error. Not a refusal (4xx): that won't change. */
export function shouldRetry(error) {
  return !(error instanceof ApiError) || error.status === 0 || error.status >= 500;
}

export function queueUpload(payload) {
  if (payload?.session_id && !pending.has(payload.session_id)) pending.set(payload.session_id, { payload, tries: 1 });
}

export const pendingCount = () => pending.size;

/** Try each waiting upload once more. Safe to call often: one run at a time. */
let running = null;
export function retryPendingUploads() {
  running ??= (async () => {
    for (const [id, entry] of [...pending]) {
      try {
        await uploadSession(entry.payload);
        pending.delete(id);
      } catch (error) {
        // Already there (409) counts as done; another refusal, or too many tries, gives up on it.
        entry.tries += 1;
        if (!shouldRetry(error) || entry.tries > MAX_TRIES) pending.delete(id);
      }
    }
  })().finally(() => {
    running = null;
  });
  return running;
}
