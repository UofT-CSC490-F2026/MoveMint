// Local attempt detection only. Completed attempts are assessed by the backend.
const DWELL = 200;
const GAP = 250;
const vector = (a, b) => [b.x - a.x, b.y - a.y, b.z - a.z];
const median = (values) => {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
};
const angle = (a, b) => {
  const size = Math.hypot(...a) * Math.hypot(...b);
  return size > 1e-8 ? Math.acos(Math.max(-1, Math.min(1, a.reduce((s, v, i) => s + v * b[i], 0) / size))) * 180 / Math.PI : NaN;
};

// How each exercise is set up and described (lib/counters/index.js cameraSetup).
const SETUP = {
  shoulder_abduction: {
    getReady: "Stand tall, arms by your sides",
    place: "with room to lift your arms out to the sides",
    clinicSpace: "a clear space, with room to lift both arms out to the sides",
    clinicPlace: "with their arms by their sides",
    repsName: "arm raises",
    chair: null,
    measures: [["arm_peak_elevation_deg", "Arm lift"], ["arm_trunk_side_lean_deg", "Side lean"]],
  },
  side_leg_raise: {
    getReady: "Stand tall, holding your chair",
    place: "with a sturdy chair beside you to hold",
    clinicSpace: "a clear space and a sturdy chair to hold",
    clinicPlace: "holding the back of the chair",
    repsName: "side leg raises",
    chair: "beside",
    measures: [["leg_peak_abduction_deg", "Leg lift"], ["leg_trunk_side_lean_deg", "Side lean"]],
  },
};

export function abductionCounter(id, limbs) {
  // Attempt thresholds are below the form target: small leg raises still need a cue.
  // Keep these in sync with data_pipeline/shared/abduction_live.py.
  const rest = id === "side_leg_raise" ? 4 : 8;
  const lift = id === "side_leg_raise" ? 6 : 12;
  const joints = id === "side_leg_raise" ? [11, 12, 23, 24, 25, 26, 27, 28] : [11, 12, 13, 14, 15, 16, 23, 24];
  const vectors = (world) => {
    if (!world || joints.some((j) => !world[j] ||
      ![world[j].x, world[j].y, world[j].z].every(Number.isFinite) ||
      (world[j].visibility ?? 1) < .5 || (world[j].presence ?? 1) < .5)) return null;
    const values = limbs.map(([a, b]) => vector(world[a], world[b]));
    return values.some((v) => Math.hypot(...v) <= 1e-8) ? null : values;
  };
  return {
    id,
    startMessage: id === "shoulder_abduction" ? "Stand tall and still with your arms by your sides" : "Stand tall and still with both feet down",
    notInStartMessage: id === "shoulder_abduction" ? "Lower your arm and stand still" : "Lower your leg and stand still",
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
            restSince = null; returnSince = null; liftSince = null; peak = 0; floor = null; active = false; atStart = false;
          }
          if (!v) {
            // A brief occlusion interrupts a hold, but does not erase the whole lift.
            restSince = null; returnSince = null; liftSince = null; atStart = false;
            return reps;
          }
          previous = t;
          neutral ??= v;
          const angles = v.map((a, i) => angle(a, neutral[i]));
          const excursion = side === "left" ? angles[0] : side === "right" ? angles[1] : Math.max(...angles);
          if (!Number.isFinite(excursion)) return reps;
          // A returned pose may sit a few degrees from calibration. Every new lift
          // must rise from that pose; standing in the return band cannot re-arm it.
          if (!active) floor = id === "side_leg_raise" ? Math.min(floor ?? excursion, excursion) : 0;
          if (active) peak = Math.max(peak, excursion);
          // Full raises keep the original return window; small raises must actually lower.
          const returnRest = active && id === "side_leg_raise" ? floor + Math.min(8, (peak - floor) / 2) : floor + rest;
          atStart = excursion <= returnRest + 1e-6;
          if (!active) {
            if (atStart) { restSince ??= t; liftSince = null; peak = 0; }
            else if (excursion >= floor + lift && restSince !== null && t - restSince >= DWELL) {
              liftSince ??= t;
              peak = Math.max(peak, excursion);
              if (t - liftSince >= DWELL) { active = true; liftSince = null; }
            } else { liftSince = null; peak = 0; }
          } else if (atStart) {
            returnSince ??= t;
            if (t - returnSince >= DWELL) {
              reps += 1; active = false; restSince = returnSince; returnSince = null;
              floor = id === "side_leg_raise" ? excursion : 0;
              peak = 0; liftSince = null;
            }
          } else returnSince = null;
          return reps;
        },
        get atStart() { return atStart; },
      };
    },
  };
}
