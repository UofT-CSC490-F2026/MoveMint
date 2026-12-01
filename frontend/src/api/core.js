// What the real API (api/http.js) and the mock one (mocks/api.js) share: the error every call throws, and
// how a 401 reaches the auth layer.

/**
 * An /api error: status, the backend's code (e.g. "expired", "invalid_code") and its plain message.
 * details: any other fields the backend sent to help fix the request, e.g. { patientIds } (ids only).
 */
export class ApiError extends Error {
  constructor(status, code, message, details = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

// The auth layer listens for "your sign-in has ended" from any call (401), real or mock.
let onSignedOut = () => {};
export function setSignedOutHandler(handler) {
  onSignedOut = handler;
}

/** A call came back 401: tell the auth layer, which signs out once with the right notice. */
export function reportSignedOut(error) {
  onSignedOut(error);
}

/** This browser's IANA zone (e.g. "America/Vancouver"), or null if it can't tell. */
export function browserTimeZone() {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return typeof zone === "string" && zone.includes("/") ? zone : null;
  } catch {
    return null;
  }
}
