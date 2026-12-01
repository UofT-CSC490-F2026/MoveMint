// @ts-check
import { BACK_TO_TODAY } from "@/copy/common.js";
/** Signed in, Back returns to the page Help was opened from (location.state.from, set by the nav and header Help
 * links), or to home when Help was opened directly. Only in-app paths are followed, never Help itself. */
export function backTo(from, home) {
  return typeof from === "string" && from.startsWith("/") && !from.startsWith("//") && !from.startsWith("/help")
    ? from
    : home;
}

const BACK_LABELS = {
  "/": BACK_TO_TODAY,
  "/progress": "Back to Progress",
  "/settings": "Back to Settings",
  "/clinician/patients": "Back to Patients",
  "/clinician/codes": "Back to Referral codes",
  "/clinician/team": "Back to Team",
};

/** "Back to Settings" for the main pages; plain "Back" for any other page; homeLabel when there's nowhere to go back to. */
export function backLabel(from, homeLabel) {
  const to = backTo(from, null);
  if (!to) return homeLabel;
  return BACK_LABELS[to.split(/[?#]/)[0]] ?? "Back";
}
