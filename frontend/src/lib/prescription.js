// @ts-check
// A plan item's prescription (the backend's "Prescriptions": sets, side, position, load, rest, days)
// in plain words, and the parts a session goes through (each set, each side). Patients and clinicians
// read the same words, so what the clinician previews is what the patient sees.
import { describeTarget } from "@/data/exercises.js";

export const MAX_SETS = 5;
export const MAX_REST_SECONDS = 300;
export const DEFAULT_REST_SECONDS = 30; // between sets, when the clinician didn't say
export const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
export const DAY_NAMES = {
  mon: "Monday",
  tue: "Tuesday",
  wed: "Wednesday",
  thu: "Thursday",
  fri: "Friday",
  sat: "Saturday",
  sun: "Sunday",
};
export const POSITION_WORDS = {
  seated: "Sitting down",
  standing_with_support: "Standing, holding a support",
  standing: "Standing, no support",
};
// Suggestions in the plan editor; anything else can be typed.
export const LOAD_SUGGESTIONS = [
  "Light band",
  "Medium band",
  "Heavy band",
  "0.5 kg weight",
  "1 kg weight",
  "2 kg weight",
  "500 ml water bottle",
  "Ankle weight, 1 kg",
];

/** An item with every field, as plans made before prescriptions (or mocks) may leave some out. */
export function withDefaults(item) {
  return { sets: 1, side: null, position: null, load: null, restSeconds: null, daysOfWeek: null, ...item };
}

const limb = (exercise) => (exercise.bodyArea === "upper" ? "arm" : "leg");

/** "10 times", "2 sets of 10 times", "10 seconds each side", "2 sets of 10 seconds, left leg only". */
export function describeAmount(exercise, item) {
  if (!exercise || !item?.target) return "";
  const { sets, side } = withDefaults(item);
  // With one side chosen, it isn't "each side".
  const amount = describeTarget(side ? { ...exercise, perSide: false } : exercise, item.target);
  return sets > 1 ? `${sets} sets of ${amount}` : amount;
}

/**
 * Everything the patient needs, as short phrases: the amount, then side, position and load when set.
 * e.g. ["2 sets of 10 times", "Left arm only", "Sitting down", "Use: red band"].
 */
export function describePrescription(exercise, item) {
  if (!exercise || !item) return [];
  const { side, position, load } = withDefaults(item);
  return [
    describeAmount(exercise, item),
    side && `${side === "left" ? "Left" : "Right"} ${limb(exercise)} only`,
    position && POSITION_WORDS[position],
    load?.description && `Use: ${load.description}`,
  ].filter(Boolean);
}

/** "Every day", "Mondays, Wednesdays and Fridays" (long) or "Mon, Wed, Fri" (short). */
export function describeDays(days, { short = false } = {}) {
  if (!days || days.length === 0 || days.length === 7) return "Every day";
  const ordered = DAYS.filter((day) => days.includes(day));
  if (short) return ordered.map((day) => DAY_NAMES[day].slice(0, 3)).join(", ");
  const names = ordered.map((day) => `${DAY_NAMES[day]}s`);
  return names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

/** For clinicians: the patient's words plus days and rest, e.g. "2 sets of 10 times · ... · Mon, Wed · 45 s rest". */
export function describeForClinician(exercise, item) {
  if (!exercise || !item) return "";
  const full = withDefaults(item);
  return [
    ...describePrescription(exercise, full),
    full.load?.kg ? `${full.load.kg} kg` : null,
    describeDays(full.daysOfWeek, { short: true }),
    full.sets > 1
      ? `${full.restSeconds ?? DEFAULT_REST_SECONDS} s rest${full.restSeconds === null ? " (default)" : ""}`
      : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

/**
 * The parts a session goes through, in order: each set, and within a set each side (left then right)
 * for exercises done on each side, or only the chosen side. [{ set: 1, side: null }] for the simplest.
 */
export function sessionParts(exercise, item) {
  const { sets, side } = withDefaults(item ?? {});
  const sides = exercise.perSide ? (side ? [side] : ["left", "right"]) : [null];
  const parts = [];
  for (let set = 1; set <= Math.max(1, sets); set += 1) for (const s of sides) parts.push({ set, side: s });
  return parts;
}

/** Seconds to rest before this part: only between sets, never before the first. */
export function restBefore(parts, index, item) {
  if (index === 0 || parts[index].set === parts[index - 1].set) return 0;
  return withDefaults(item ?? {}).restSeconds ?? DEFAULT_REST_SECONDS;
}

/**
 * What the patient did, from each part's result ({ set, side, reps, seconds }): sets as the backend
 * takes them ([{ set, sides: [...] }]) and each side's total over all sets.
 */
export function combineParts(done) {
  const sets = [];
  for (const { set, side, reps, seconds } of done) {
    let entry = sets.find((s) => s.set === set);
    if (!entry) sets.push((entry = { set, sides: [] }));
    entry.sides.push({ side, reps, seconds });
  }
  const totals = [];
  for (const { side, reps, seconds } of done) {
    const total = totals.find((t) => t.side === side);
    if (total) {
      total.reps += reps;
      total.seconds += seconds;
    } else totals.push({ side, reps, seconds });
  }
  return { sets, sides: totals };
}
