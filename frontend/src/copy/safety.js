// @ts-check
/**
 * Safety and emergency wording, in one place. Every screen that shows or says it uses these, so a change is
 * one reviewed edit and the screens can't drift apart. Treat a change here like a clinical change: have the
 * team agree the new wording, and update the test that pins the exact 911 sentence (test/safetyCopy.test.js).
 *
 * The spoken versions sit next to the written ones so they change together. They write 911 as "9 1 1" so
 * every voice reads it digit by digit (some read "911" as "nine hundred eleven").
 */

/** Above the list of signs that need 911. */
export const CALL_911_NOW_IF = "Call 911 now if you have:";

/** The signs that need 911, in plain words. */
export const CALL_911_SIGNS = Object.freeze([
  "chest pain or pressure",
  "trouble breathing",
  "a sudden bad headache, or you feel faint",
  "a fall where you are hurt",
]);

/** What to do when feeling unwell during exercise. */
export const UNWELL_ADVICE = "Stop exercising and sit down on a nearby seat. Rest until you feel better.";

/** After a possible fall, or anywhere something has gone wrong. */
export const URGENT_HELP = "If you are hurt or need urgent help, call 911.";

/** Said wherever an alert or the app's help could be mistaken for an emergency service. */
export const NO_EMERGENCY_SERVICES = "MoveMint does not call emergency services.";

/** Spoken when "I feel unwell" is pressed. */
export const SPOKEN_UNWELL =
  "Stop and sit down. If you have chest pain, trouble breathing, or feel faint, call 9 1 1 now.";

/** Spoken when the exercise stops after a possible fall. */
export const SPOKEN_FALL_STOPPED =
  "Your exercise has stopped. If you are hurt or need urgent help, call 9 1 1. MoveMint does not call emergency services.";

/** The unwell advice and the 911 list, as one line to read aloud. */
export const SPOKEN_UNWELL_HELP = `${UNWELL_ADVICE} ${CALL_911_NOW_IF.replace("911", "9 1 1")} ${CALL_911_SIGNS.join(", ")}.`;
