// MediaPipe pose capture and the payload_version "1" contract (data_pipeline/README.md, "Frontend sessions").
import { FilesetResolver, PoseLandmarker } from "@mediapipe/tasks-vision";

import { TASKS_VISION_VERSION } from "@/config.js";

export { TASKS_VISION_VERSION };
export const MODEL_NAME = "pose_landmarker_full";
// Served by the app itself (scripts/mediapipe-assets.mjs puts them in public/mediapipe/): no CDN is contacted.
const WASM_URL = `${import.meta.env.BASE_URL}mediapipe/wasm`;
const MODEL_URL = `${import.meta.env.BASE_URL}mediapipe/${MODEL_NAME}.task`;
export const NUM_POSES = 2; // a frame counts only when exactly one pose is found

// Same thresholds as data_pipeline/shared/segmentation.py, for a rough live count only
// (counters/sit_to_stand.js) and to tell standing from sitting (framing.js).
export const SEATED_MAX_DEG = 120;
export const STANDING_MIN_DEG = 150;

export async function createLandmarker() {
  // MediaPipe may report successful initialization even when its image pipeline
  // cannot create a graphics context. Catch that before starting camera frames.
  const canvas = document.createElement("canvas");
  const gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
  if (!gl || gl.isContextLost()) {
    const error = new Error("Body tracking requires a working WebGL context");
    error.name = "WebGLUnavailableError";
    throw error;
  }
  gl.getExtension("WEBGL_lose_context")?.loseContext();
  const fileset = await FilesetResolver.forVisionTasks(WASM_URL);
  const options = (delegate) => ({
    baseOptions: { modelAssetPath: MODEL_URL, delegate },
    runningMode: "VIDEO",
    numPoses: NUM_POSES,
  });
  try {
    return { landmarker: await PoseLandmarker.createFromOptions(fileset, options("GPU")), delegate: "GPU" };
  } catch (error) {
    console.warn("GPU delegate failed, using CPU", error);
    return { landmarker: await PoseLandmarker.createFromOptions(fileset, options("CPU")), delegate: "CPU" };
  }
}

const round5 = (value) => (Number.isFinite(value) ? Math.round(value * 1e5) / 1e5 : null);
const optional = (value) => (value === undefined || value === null ? null : round5(value));

/** [x, y, z, visibility, presence] rows; non-finite numbers become null, which the backend cleans. */
export const landmarkRows = (points) =>
  points.map((p) => [round5(p.x), round5(p.y), round5(p.z), optional(p.visibility), optional(p.presence)]);

/** The angle between two vectors ([x, y, z]) in degrees; NaN when either has (almost) no length. */
export function vectorAngle(u, v) {
  const size = Math.hypot(...u) * Math.hypot(...v);
  if (!(size > 1e-8)) return NaN;
  const dot = u.reduce((sum, value, i) => sum + value * v[i], 0);
  return (Math.acos(Math.max(-1, Math.min(1, dot / size))) * 180) / Math.PI;
}

/** The angle at b (degrees) between the points a and c ({ x, y, z }). */
function angle(a, b, c) {
  return vectorAngle([a.x - b.x, a.y - b.y, a.z - b.z], [c.x - b.x, c.y - b.y, c.z - b.z]);
}

/** Mean knee angle (deg) from world landmarks; NaN when a leg joint is missing. */
export function kneeAngle(world) {
  if (!world) return NaN;
  return (angle(world[23], world[25], world[27]) + angle(world[24], world[26], world[28])) / 2;
}

// The server replaces participant_id with the signed-in patient's own (see backend/README.md), but the
// payload contract still needs a valid placeholder.
export const PLACEHOLDER_PARTICIPANT = "patient";

export function buildPayload({
  sessionId,
  participantId = PLACEHOLDER_PARTICIPANT,
  exerciseId = "sit_to_stand",
  cameraView,
  capturedAt,
  calibrationMs,
  frames,
  video,
  delegate,
  timeSource,
  liveRepEstimate,
}) {
  return {
    payload_version: "1",
    session_id: sessionId,
    participant_id: participantId,
    exercise_id: exerciseId,
    captured_at: capturedAt,
    camera_view: cameraView || null,
    calibration: calibrationMs ? { start_ms: 0, end_ms: calibrationMs } : null,
    client: {
      tasks_vision_version: TASKS_VISION_VERSION,
      model: MODEL_NAME,
      num_poses: NUM_POSES,
      delegate,
      time_source: timeSource,
      video_width: video.videoWidth,
      video_height: video.videoHeight,
      user_agent: navigator.userAgent,
      ...(Number.isFinite(liveRepEstimate) ? { live_rep_estimate: liveRepEstimate } : {}),
    },
    frames,
  };
}
