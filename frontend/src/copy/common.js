// @ts-check
// Phrases used on more than one screen, so they read the same everywhere. Text used on one screen only
// stays in that screen's JSX, next to its markup (decision in docs/frontend-refactor.md, section 6).
// Safety and emergency wording is in copy/safety.js.

/** MoveMint can't be reached: a heading. */
export const OFFLINE_TITLE = "We couldn’t reach MoveMint";
/** MoveMint can't be reached: a message, with what to do. */
export const OFFLINE = `${OFFLINE_TITLE}. Check that your internet is on, then try again.`;

/** The way back to the patient's home screen. */
export const BACK_TO_TODAY = "Back to Today";
