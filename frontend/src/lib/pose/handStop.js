// @ts-check
// Hands-free stop: both hands held above the head. One hand still means ready between sets.
import { VISIBLE } from "@/lib/pose/framing.js";

export const HAND_HOLD_MS = 1500;
export const HAND_NOTICE_MS = 400; // say so once it looks deliberate
const GAP_MS = 250; // short tracking dropouts don't start it again
const ABOVE_NOSE = 0.15; // torso lengths: hands at the sides, crossed, or held out in front don't count

function raisedHandCount(points) {
  if (!points) return 0;
  const torso = (points[23].y + points[24].y - points[11].y - points[12].y) / 2;
  if (!(torso > 0)) return 0;
  return [15, 16].filter(
    (wrist) => (points[wrist].visibility ?? 1) >= VISIBLE && points[wrist].y < points[0].y - ABOVE_NOSE * torso,
  ).length;
}

export const handRaised = (points) => raisedHandCount(points) > 0;
export const bothHandsRaised = (points) => raisedHandCount(points) === 2;

/** update(raised, tMs) → { startedAt, held, done }: startedAt is when the hand went up, or null. */
export function createHandStop() {
  let startedAt = null;
  let lastUp = null;
  return {
    update(raised, tMs) {
      if (raised) {
        startedAt ??= tMs;
        lastUp = tMs;
      } else if (startedAt !== null && tMs - lastUp > GAP_MS) {
        startedAt = null;
      }
      const held = startedAt === null ? 0 : lastUp - startedAt;
      return { startedAt, held, done: held >= HAND_HOLD_MS };
    },
  };
}
