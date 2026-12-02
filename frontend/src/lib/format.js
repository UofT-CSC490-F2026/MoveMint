// @ts-check
// How dates and numbers are written, in Canadian English, everywhere in the app.
//
// Two kinds of date come from the API:
//   - moments ("2026-11-23T15:00:00Z"): shown in this device's time zone (formatDate, formatDateTime, ago).
//   - calendar days ("2026-11-23"): the patient's own day. Read at noon UTC so no time zone moves them
//     to the day before (formatDay).

const LOCALE = "en-CA";
/** @type {Intl.DateTimeFormatOptions} */
const DATE = { year: "numeric", month: "short", day: "numeric" }; // "Nov 23, 2026"
/** @type {Intl.DateTimeFormatOptions} */
const DATE_TIME = { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }; // "Nov 23, 3:00 p.m."
/** "Monday, November 24" */
export const LONG_DAY = /** @type {const} */ ({ weekday: "long", month: "long", day: "numeric" });

/** A moment as a date, or "—" when there's none. @param {string | null | undefined} iso */
export const formatDate = (iso) => (iso ? new Date(iso).toLocaleDateString(LOCALE, DATE) : "—");

/** A moment as a date and time, or "—". @param {string | null | undefined} iso */
export const formatDateTime = (iso) => (iso ? new Date(iso).toLocaleString(LOCALE, DATE_TIME) : "—");

/** A moment in full: "Monday, November 24, 3:00 p.m." @param {string} iso */
export const formatLongDateTime = (iso) =>
  new Date(iso).toLocaleString(LOCALE, { ...LONG_DAY, hour: "numeric", minute: "2-digit" });

/**
 * A calendar day ("YYYY-MM-DD") in the given style, without a time zone shift.
 * @param {string} day @param {Intl.DateTimeFormatOptions} [options]
 */
export const formatDay = (day, options = DATE) =>
  new Date(`${day}T12:00:00Z`).toLocaleDateString(LOCALE, { ...options, timeZone: "UTC" });

/** A date on this device, in full: "Monday, November 24". @param {Date} date */
export const formatLongDate = (date) => date.toLocaleDateString(LOCALE, LONG_DAY);

/** This device's calendar day as "YYYY-MM-DD" (to compare with the API's days). */
export function localDay(date = new Date()) {
  const pad = (/** @type {number} */ n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/**
 * "Today", "Yesterday", "5 days ago", or "Never": how fresh someone's data is.
 * @param {string | null | undefined} iso
 */
export function ago(iso, now = new Date()) {
  if (!iso) return "Never";
  const then = new Date(iso);
  const days = Math.floor(
    (Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) -
      Date.UTC(then.getFullYear(), then.getMonth(), then.getDate())) /
      864e5,
  );
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  return `${days} days ago`;
}

/** A 0 to 1 fraction as "75%", or "—" when unknown. @param {number | null | undefined} value */
export const percent = (value) => (value === null || value === undefined ? "—" : `${Math.round(value * 100)}%`);
