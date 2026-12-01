// @ts-check
/**
 * Which step of an exercise session is showing, and what has been done so far: a reducer, so the whole flow
 * is in one place and can be tested without rendering (test/sessionFlow.test.js). pages/Session.jsx shows
 * the step and does the side effects (camera, saving, uploads); this only decides what comes next.
 *
 * Steps: safety → howto (How to do it) → camera (camera sessions) → countin (LiveSession) or exercise
 * (tap-to-count) → rest between sets → … → summary. For exercises done on each side, howto shows again
 * before the second side's first set, with that side's picture. "unwell" and "fall" can come from any exercising step; "locked" when the exercise
 * hasn't been introduced in clinic yet.
 * mode: "live" uses the camera; "manual" is tap-to-count (no camera counter, or the camera can't be used).
 */
import { combineParts } from "@/lib/prescription.js";

/**
 * @typedef {{ set: number, side: string | null }} Part
 * @typedef {{ set: number, side: string | null, reps: number, seconds: number, startedAt?: string, endedAt?: string }} DonePart
 * @typedef {{ step: string, mode: "live" | "manual", partIndex: number, done: DonePart[], result: object | null,
 *   safetyPassed: boolean, unwellAnswer: object | null, fall: { report: object, answer: object | null } | null }} SessionState
 */

/** The first state: on the safety check, or back on camera setup when the address says so (?step=camera). */
export function initialSession({ tracking, resumeCamera = false }) {
  const live = tracking === "live";
  return {
    step: resumeCamera && live ? "camera" : "safety",
    mode: live ? "live" : "manual",
    partIndex: 0,
    done: [],
    result: null,
    safetyPassed: false,
    unwellAnswer: null, // null while it's being saved, then the server's answer or { failed: true }
    fall: null, // { report, answer }: the possible fall and what saving it said
  };
}

const exercising = (mode) => (mode === "live" ? "countin" : "exercise");
const afterHowTo = (mode) => (mode === "live" ? "camera" : "exercise");

/** The first part on its side (not the first part of all): How to do it shows that side first. @param {Part[]} parts */
export function startsNewSide(parts, index) {
  const side = parts[index]?.side;
  return Boolean(side) && index > 0 && !parts.slice(0, index).some((p) => p.side === side);
}

/**
 * Everything done so far as one result (set by set, and each side's total).
 * context: { exercise, target, parts, part } from the page.
 */
export function resultOf(done, { exercise, target, parts, part }, mode, stoppedEarly, now) {
  return {
    exerciseId: exercise.id,
    kind: exercise.kind,
    mode,
    target,
    ...combineParts(done.length ? done : [{ ...part, reps: 0, seconds: 0 }]),
    stoppedEarly,
    startedAt: done[0]?.startedAt ?? now,
    endedAt: done.at(-1)?.endedAt ?? now,
    setsPlanned: parts.at(-1).set, // for the summary only
  };
}

/** @param {SessionState} state @param {{ type: string, [key: string]: any }} action @returns {SessionState} */
export function sessionReducer(state, action) {
  switch (action.type) {
    // Today's plan arrived. No camera counter for this position: tap-to-count. Not introduced yet: locked.
    case "PLAN_LOADED": {
      let next = state;
      if (!action.canTrackLive) {
        next = {
          ...next,
          mode: "manual",
          step: next.step === "camera" ? (next.safetyPassed ? "exercise" : "safety") : next.step,
        };
      }
      if (action.locked && ["safety", "howto", "camera"].includes(next.step)) next = { ...next, step: "locked" };
      return next;
    }
    case "SAFETY_PASSED":
      return { ...state, safetyPassed: true, step: "howto" };
    case "HOWTO_DONE":
      return { ...state, step: afterHowTo(state.mode) };
    case "CAMERA_READY":
      return { ...state, step: "countin" };
    case "SWITCHED_TO_MANUAL":
      return { ...state, mode: "manual", step: "exercise" };
    case "BACK_TO_SAFETY":
      return { ...state, step: "safety" };
    case "BACK_TO_HOWTO":
      return { ...state, step: "howto" };
    case "BACK_TO_CAMERA":
      return { ...state, step: "camera" };

    // A part (one set, one side) is done: the next part (resting first between sets, or How to do it
    // before a new side), or the summary.
    // action: { entry: DonePart, stoppedEarly, mode, restNext: rest before the next part?, context, now }
    case "PART_FINISHED": {
      const done = [...state.done, action.entry];
      const nextIndex = state.partIndex + 1;
      if (action.stoppedEarly || nextIndex >= action.context.parts.length) {
        return {
          ...state,
          done,
          step: "summary",
          result: resultOf(done, action.context, action.mode, action.stoppedEarly, action.now),
        };
      }
      const step = action.restNext
        ? "rest"
        : startsNewSide(action.context.parts, nextIndex)
          ? "howto"
          : exercising(action.mode);
      return { ...state, done, partIndex: nextIndex, step };
    }
    // After resting: on camera, back to finding their spot (they may have sat down or moved), then count in.
    case "REST_DONE":
      return { ...state, step: state.mode === "live" ? "camera" : "exercise" };
    case "STOPPED_DURING_REST":
      return { ...state, step: "summary", result: resultOf(state.done, action.context, state.mode, true, action.now) };

    case "UNWELL":
      return { ...state, step: "unwell", unwellAnswer: null };
    case "UNWELL_SAVED":
      return { ...state, unwellAnswer: action.answer };

    case "FALL_DETECTED":
      return { ...state, step: "fall", fall: { report: action.report, answer: null } };
    case "FALL_SAVING":
      return state.fall ? { ...state, fall: { ...state.fall, answer: null } } : state;
    case "FALL_SAVED":
      return state.fall ? { ...state, fall: { ...state.fall, answer: action.answer } } : state;

    // From the summary: the same exercise again. The safety check was just done.
    case "TRY_AGAIN":
      return { ...state, done: [], result: null, partIndex: 0, step: state.mode === "live" ? "camera" : "exercise" };
    // Saving found it isn't introduced yet after all (the care team changed it meanwhile).
    case "NEEDS_BASELINE":
      return { ...state, step: "locked" };
    default:
      throw new Error(`Unknown session action ${action.type}`);
  }
}

const SIDE_NAMES = { left: "Left side", right: "Right side" };

/** "Set 1 of 2 · Left side"; empty for a single set on no particular side. @param {Part[]} parts */
export function partLabel(parts, index) {
  const part = parts[index];
  const sets = parts.at(-1).set;
  return [sets > 1 && `Set ${part.set} of ${sets}`, part.side && SIDE_NAMES[part.side]].filter(Boolean).join(" · ");
}

/** What comes after this part: "Finish", "Next: set 2" or "Next: right side". @param {Part[]} parts */
export function nextLabel(parts, index) {
  const next = parts[index + 1];
  if (!next) return "Finish";
  if (next.set !== parts[index].set) return `Next: set ${next.set}`;
  return `Next: ${next.side} side`;
}

/** Which of today's stops this session is for: the first one for this exercise not done yet. */
export function findStop(plan, exerciseId) {
  const open = plan.findIndex((item) => item.exerciseId === exerciseId && item.status !== "done");
  return open >= 0 ? open : plan.findIndex((item) => item.exerciseId === exerciseId);
}
