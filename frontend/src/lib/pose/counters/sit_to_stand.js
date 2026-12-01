// @ts-check
// Camera counter for sit to stand: one rep per stand-up that follows a sit (knee angle, with
// hysteresis and a minimum dwell time). Same thresholds as data_pipeline/shared/segmentation.py, for a
// rough live count only: the pipeline does the real measuring.
import { SEATED_MAX_DEG, STANDING_MIN_DEG, kneeAngle } from "@/lib/pose/pose.js";

const MIN_DWELL_MS = 200;

export default {
  id: "sit_to_stand",
  // Calibration: the position they hold still in for the first seconds, which the pipeline measures from.
  startMessage: "Stand tall and still in front of your chair",
  notInStartMessage: "Stand up tall and stay still",
  setup: {
    getReady: "Stand tall in front of your chair",
    place: "with your chair behind you",
    clinicSpace: "a clear space and a sturdy chair",
    clinicPlace: "in front of the chair",
    repsName: "sit-to-stands",
    chair: "behind",
    supportName: "chair",
    measures: [
      ["knee_rom_deg", "Knee bend"],
      ["trunk_lean_max_deg", "Forward lean"],
    ],
  },
  inStartPosition: (world) => kneeAngle(world) > STANDING_MIN_DEG,
  create() {
    let confirmed = null; // last state that lasted MIN_DWELL_MS
    let candidate = null;
    let since = 0;
    let reps = 0;
    let knee = NaN;
    return {
      /** Every frame while exercising: world landmarks (or null) and ms since the recording began. Returns the reps so far. */
      update(world, tMs) {
        knee = kneeAngle(world);
        const state = !Number.isFinite(knee)
          ? null
          : knee < SEATED_MAX_DEG
            ? "seated"
            : knee > STANDING_MIN_DEG
              ? "standing"
              : null;
        if (state === null) return reps;
        if (state !== candidate) {
          candidate = state;
          since = tMs;
        }
        if (candidate !== confirmed && tMs - since >= MIN_DWELL_MS) {
          if (confirmed === "seated" && candidate === "standing") reps += 1;
          confirmed = candidate;
        }
        return reps;
      },
      /** Back in the start position (standing tall): where they are now is where the next rep must end. */
      get atStart() {
        return confirmed === "standing" && knee > STANDING_MIN_DEG;
      },
    };
  },
};
