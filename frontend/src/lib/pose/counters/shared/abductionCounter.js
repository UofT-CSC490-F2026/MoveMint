// @ts-check
// Local attempt detection only. Completed attempts are assessed by the backend.
import { vectorAngle } from "@/lib/pose/pose.js";

const DWELL = 200;
const GAP = 500;
const vector = (a, b) => [b.x - a.x, b.y - a.y, b.z - a.z];
const median = (values) => {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
};
const angle = vectorAngle; // between two directions ([x, y, z]), in degrees

// How each exercise is set up and described (lib/pose/counters/index.js cameraSetup).
const SETUP = {
  shoulder_abduction: {
    getReady: "Stand tall, arms by your sides",
    place: "with room to lift your arms out to the sides",
    clinicSpace: "a clear space, with room to lift both arms out to the sides",
    clinicPlace: "with their arms by their sides",
    repsName: "arm raises",
    chair: null,
    supportName: null,
    measures: [
      ["arm_peak_elevation_deg", "Arm lift"],
      ["arm_trunk_side_lean_deg", "Side lean"],
    ],
  },
  side_leg_raise: {
    getReady: "Stand tall, holding your support",
    place: "with a sturdy support beside you, like a chair or a walker with the brakes on",
    clinicSpace: "a clear space and a sturdy support to hold, like a chair or a walker",
    clinicPlace: "holding the support",
    repsName: "side leg raises",
    chair: "beside", // drawn as a chair, but any sturdy support will do
    supportName: "sturdy support",
    measures: [
      ["leg_peak_abduction_deg", "Leg lift"],
      ["leg_trunk_side_lean_deg", "Side lean"],
    ],
  },
};

export function abductionCounter(id, limbs) {
  // Attempt thresholds are below the form target: small leg raises still need a cue.
  // Keep these in sync with data_pipeline/shared/abduction_live.py.
  const rest = id === "side_leg_raise" ? 4 : 8;
  const lift = id === "side_leg_raise" ? 6 : 12;
  // Wrists/ankles are needed for form scoring, not to see a thigh/upper-arm lift.
  const joints = id === "side_leg_raise" ? [11, 12, 23, 24, 25, 26] : [11, 12, 13, 14, 23, 24];
  const vectors = (world) => {
    if (
      !world ||
      joints.some(
        (j) =>
          !world[j] ||
          ![world[j].x, world[j].y, world[j].z].every(Number.isFinite) ||
          (world[j].visibility ?? 1) < 0.5 ||
          (world[j].presence ?? 1) < 0.5,
      )
    )
      return null;
    const values = limbs.map(([a, b]) => vector(world[a], world[b]));
    return values.some((v) => Math.hypot(...v) <= 1e-8) ? null : values;
  };
  return {
    id,
    startMessage:
      id === "shoulder_abduction"
        ? "Stand tall and still with your arms by your sides"
        : "Stand tall and still with both feet down",
    notInStartMessage:
      id === "shoulder_abduction" ? "Lower your arm and stand still" : "Lower your leg and stand still",
    setup: SETUP[id],
    inStartPosition(world) {
      const v = vectors(world);
      return Boolean(v && v.every((a) => angle(a, [0, 1, 0]) < 20));
    },
    create(side = null) {
      let neutral = null;
      let restSince = null;
      let returnSince = null;
      let liftSince = null;
      let peak = 0;
      let floor = null;
      let history = [[], []];
      let otherSideSince = null;
      let hint = null;
      let active = false;
      let atStart = false;
      let previous = null;
      let reps = 0;
      return {
        // Same per-axis median as backend calibration; never anchor to one noisy frame.
        calibrate(worlds) {
          const reference = worlds.map(vectors).filter(Boolean);
          if (reference.length < 5) return;
          neutral = limbs.map((_, i) => [0, 1, 2].map((axis) => median(reference.map((v) => v[i][axis]))));
        },
        update(world, t) {
          const v = vectors(world);
          if (previous !== null && t - previous > GAP) {
            restSince = null;
            returnSince = null;
            liftSince = null;
            peak = 0;
            floor = null;
            active = false;
            atStart = false;
            history = [[], []];
            otherSideSince = null;
            hint = null;
          }
          if (!v) {
            // A brief occlusion interrupts a hold, but does not erase the whole lift.
            restSince = null;
            returnSince = null;
            liftSince = null;
            atStart = false;
            otherSideSince = null;
            hint = null;
            return reps;
          }
          previous = t;
          neutral ??= v;
          const angles = v.map((a, i) => {
            history[i].push(angle(a, neutral[i]));
            if (history[i].length > 3) history[i].shift();
            return median(history[i]);
          });
          const excursion = side === "left" ? angles[0] : side === "right" ? angles[1] : Math.max(...angles);
          if (!Number.isFinite(excursion)) return reps;
          const other = side === "left" ? angles[1] : angles[0];
          if (side && other > Math.max(20, excursion * 1.8)) {
            otherSideSince ??= t;
            if (t - otherSideSince >= 600)
              hint = `Lift your ${side} ${id === "side_leg_raise" ? "leg" : "arm"} for this set.`;
          } else {
            otherSideSince = null;
            hint = null;
          }
          // A returned pose may sit a few degrees from calibration. Every new lift
          // must rise from that pose; standing in the return band cannot re-arm it.
          if (!active) floor = Math.min(floor ?? excursion, excursion);
          if (active) peak = Math.max(peak, excursion);
          // A full lift may return with a modest tracking/posture offset. Keep the
          // return below half the lift so a held limb cannot count as a cycle.
          const range = peak - floor;
          const returnRest = active
            ? floor + Math.min(range / 2, Math.max(rest, Math.min(id === "side_leg_raise" ? 12 : 25, range / 4)))
            : floor + rest;
          atStart = excursion <= returnRest + 1e-6;
          if (!active) {
            if (atStart) {
              restSince ??= t;
              liftSince = null;
              peak = 0;
            } else if (excursion >= floor + lift && restSince !== null && t - restSince >= DWELL) {
              liftSince ??= t;
              peak = Math.max(peak, excursion);
              if (t - liftSince >= DWELL) {
                active = true;
                liftSince = null;
              }
            } else {
              liftSince = null;
              peak = 0;
            }
          } else if (atStart) {
            returnSince ??= t;
            if (t - returnSince >= DWELL) {
              reps += 1;
              active = false;
              restSince = returnSince;
              returnSince = null;
              floor = excursion;
              peak = 0;
              liftSince = null;
            }
          } else returnSince = null;
          return reps;
        },
        get atStart() {
          return atStart;
        },
        get hint() {
          return hint;
        },
      };
    },
  };
}
