// @ts-check
// What the session screens say aloud, in one place, so a session can fetch the natural voice for its
// lines ahead (lib/speech/speech.js preloadSpeech) and the counts and cues play on time.
import { COUNT_IN_S } from "@/lib/session/liveSession.js";
import { cameraSetup } from "@/lib/pose/counters/index.js";
import { SPOKEN_UNWELL } from "@/copy/safety.js";

const SIDE_NAMES = { left: "Left side", right: "Right side" };

export const UNWELL_LINE = SPOKEN_UNWELL; // the wording lives in copy/safety.js

// Tap-to-count
export const PAUSED = "Paused. Take your time.";
export const CARRY_ON = "Carry on when you are ready.";
export const HOLD = "Hold.";
export const HOLD_DONE_LAST = "Done. Well done.";
export const HOLD_DONE = "Done. Rest for a moment.";
export const FOOT_DOWN = "That’s fine. Well done for trying.";

export const instructionsLine = (exercise, side) =>
  side ? `${SIDE_NAMES[side]}. ${exercise.instructions}` : exercise.instructions;

/** Spoken after each counted rep: the number, with a little encouragement at the right moments. */
export function repCue(count, total) {
  if (count === total) return `${count}. That’s all ${total}. Well done.`;
  if (count === total - 1) return `${count}. One more.`;
  if (total >= 6 && count === Math.ceil(total / 2)) return `${count}. Halfway there.`;
  return String(count);
}

// Camera sessions
export const getReadyText = (exercise) =>
  `Get ready. ${cameraSetup(exercise).getReady}. First, we'll check your position. Stay standing still while we check.`;
export const CALIBRATE = "Stand still. Checking your position.";
export const BEGIN = "You're ready. Now begin your exercise. To stop, raise both hands above your head.";
const movementSideName = (exercise, side) =>
  side && ["arm_abduction", "shoulder_abduction", "side_leg_raise"].includes(exercise.id)
    ? `${side === "left" ? "Left" : "Right"} ${exercise.id === "side_leg_raise" ? "leg" : "arm"}`
    : null;
export const getReadyLine = (exercise, side) => {
  const name = movementSideName(exercise, side);
  return name ? `${name}. ${getReadyText(exercise)}` : getReadyText(exercise);
};
export const beginLine = (exercise, side) => {
  const name = movementSideName(exercise, side);
  return name ? `${name}. ${BEGIN}` : BEGIN;
};
export const LOST = "I can't see you. Step back into view.";
export const FOUND = "I can see you again.";
export const liveRepLine = (reps, total) => (reps >= total ? `${reps}. That's all ${total}. Well done!` : String(reps));

const repsTarget = (exercise, target) => target?.reps ?? exercise.defaultTarget?.reps ?? 10;

/**
 * Everything a session of this exercise may say that's known in advance. Corrections from the camera
 * counter aren't; they're fetched the first time they're said. The unwell message comes first.
 */
export function sessionLines(exercise, target, { sides = [null], live = false } = {}) {
  const total = repsTarget(exercise, target);
  const lines = [UNWELL_LINE];
  if (live) {
    lines.push(CALIBRATE, LOST, FOUND);
    for (const side of sides) lines.push(getReadyLine(exercise, side), beginLine(exercise, side));
    for (let n = 1; n <= COUNT_IN_S; n += 1) lines.push(String(n));
    for (let reps = 1; reps <= total; reps += 1) lines.push(liveRepLine(reps, total));
  }
  lines.push(...sides.map((side) => instructionsLine(exercise, side)), CARRY_ON, PAUSED);
  if (exercise.kind === "hold") lines.push("3", "2", "1", HOLD, HOLD_DONE, HOLD_DONE_LAST, FOOT_DOWN);
  else for (let count = 1; count <= total; count += 1) lines.push(repCue(count, total));
  return lines;
}
