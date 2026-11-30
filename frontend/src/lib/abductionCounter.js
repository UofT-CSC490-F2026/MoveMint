// Local attempt detection only. Completed attempts are assessed by the backend.
const REST = 8;
const LIFT = 12;
const DWELL = 200;
const GAP = 250;
const vector = (a, b) => [b.x - a.x, b.y - a.y, b.z - a.z];
const angle = (a, b) => {
  const size = Math.hypot(...a) * Math.hypot(...b);
  return size > 1e-8 ? Math.acos(Math.max(-1, Math.min(1, a.reduce((s, v, i) => s + v * b[i], 0) / size))) * 180 / Math.PI : NaN;
};

export function abductionCounter(id, limbs) {
  const vectors = (world) => {
    if (!world || limbs.flat().some((j) => !world[j] ||
      ![world[j].x, world[j].y, world[j].z].every(Number.isFinite) ||
      (world[j].visibility ?? 1) < .5 || (world[j].presence ?? 1) < .5)) return null;
    return limbs.map(([a, b]) => vector(world[a], world[b]));
  };
  return {
    id,
    startMessage: id === "shoulder_abduction" ? "Stand tall and still with your arms by your sides" : "Stand tall and still with both feet down",
    notInStartMessage: "Lower your raised limb and stand still",
    inStartPosition(world) {
      const v = vectors(world);
      return Boolean(v && v.every((a) => angle(a, [0, 1, 0]) < 20));
    },
    create(side = null) {
      let neutral = null;
      let restSince = null;
      let returnSince = null;
      let active = false;
      let atStart = false;
      let previous = null;
      let reps = 0;
      return {
        update(world, t) {
          const v = vectors(world);
          if (!v || (previous !== null && t - previous > GAP)) {
            restSince = null; returnSince = null; active = false; atStart = false;
            previous = v ? t : null;
            if (!v) return reps;
          }
          previous = t;
          neutral ??= v;
          const angles = v.map((a, i) => angle(a, neutral[i]));
          const excursion = side === "left" ? angles[0] : side === "right" ? angles[1] : Math.max(...angles);
          if (!Number.isFinite(excursion)) return reps;
          atStart = excursion <= REST;
          if (!active) {
            if (atStart) restSince ??= t;
            else if (excursion >= LIFT) {
              active = restSince !== null && t - restSince >= DWELL;
              if (!active) restSince = null;
            }
          } else if (atStart) {
            returnSince ??= t;
            if (t - returnSince >= DWELL) {
              reps += 1; active = false; restSince = returnSince; returnSince = null;
            }
          } else returnSince = null;
          return reps;
        },
        get atStart() { return atStart; },
      };
    },
  };
}
