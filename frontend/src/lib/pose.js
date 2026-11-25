// MediaPipe pose capture and the payload_version "1" contract (a2/pipelines/README.md, "Frontend sessions").
import { FilesetResolver, PoseLandmarker } from "@mediapipe/tasks-vision";

export const TASKS_VISION_VERSION = "1.1.1"; // keep in sync with package.json
export const MODEL_NAME = "pose_landmarker_full";
const WASM_URL = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${TASKS_VISION_VERSION}/wasm`;
const MODEL_URL =
  "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task";
export const NUM_POSES = 2; // a frame counts only when exactly one pose is found

// Same thresholds as a2/pipelines/shared/segmentation.py, for a rough live count only.
export const SEATED_MAX_DEG = 120;
export const STANDING_MIN_DEG = 150;
const MIN_DWELL_MS = 200;

export async function createLandmarker() {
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

function angle(a, b, c) {
  const u = [a.x - b.x, a.y - b.y, a.z - b.z];
  const v = [c.x - b.x, c.y - b.y, c.z - b.z];
  const dot = u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
  const norm = Math.hypot(...u) * Math.hypot(...v);
  return norm ? (Math.acos(Math.max(-1, Math.min(1, dot / norm))) * 180) / Math.PI : NaN;
}

/** Mean knee angle (deg) from world landmarks; NaN when a leg joint is missing. */
export function kneeAngle(world) {
  if (!world) return NaN;
  return (angle(world[23], world[25], world[27]) + angle(world[24], world[26], world[28])) / 2;
}

/** Live counter: one rep per stand-up that follows a sit (hysteresis plus a minimum dwell time). */
export function createRepCounter() {
  let confirmed = null; // last state that lasted MIN_DWELL_MS
  let candidate = null;
  let since = 0;
  let reps = 0;
  return {
    update(knee, tMs) {
      const state = !Number.isFinite(knee) ? null : knee < SEATED_MAX_DEG ? "seated" : knee > STANDING_MIN_DEG ? "standing" : null;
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
    get state() {
      return confirmed;
    },
  };
}

// The server replaces participant_id with the signed-in patient's own (see backend/README.md), but the
// payload contract still needs a valid placeholder.
export const PLACEHOLDER_PARTICIPANT = "patient";

export function buildPayload({
  sessionId, participantId = PLACEHOLDER_PARTICIPANT, exerciseId = "sit_to_stand", cameraView, capturedAt,
  calibrationMs, frames, video, delegate, timeSource, liveRepEstimate,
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
