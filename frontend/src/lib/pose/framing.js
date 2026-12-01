// @ts-check
// "Where to stand" checks for the camera setup step, from MediaPipe image landmarks (0 to 1).
// Directions are from the patient's point of view: the camera's left is the patient's right.

import { STANDING_MIN_DEG, kneeAngle } from "@/lib/pose/pose.js";

export const VISIBLE = 0.5;
const EDGE = 0.02;
const NOSE = 0;
const SHOULDERS = [11, 12];
const HIPS = [23, 24];
const KNEES = [25, 26];
const ANKLES = [27, 28];
const BODY = [...SHOULDERS, ...HIPS, ...KNEES, ...ANKLES]; // the joints the pipeline needs
const HEAD_ABOVE_NOSE = 0.25; // top of the head, in torso lengths above the nose
const MAX_BODY = 0.9; // of the picture height; taller than this needs a step back, not a tilt
const MIN_BODY = 0.55; // much smaller than the outline
const MAX_TILT_DEG = 20; // the pipeline rejects more than 30 (data_pipeline/shared/calibration.py)
// Hips this near the middle, so the corner cards (FullScreen.jsx) never sit over the person.
const MIDDLE = [0.35, 0.65];

const seen = (point) => Boolean(point) && (point.visibility ?? 1) >= VISIBLE;
const problem = (code, message) => ({ ok: false, code, message });

/** Torso height in the picture, as a fraction of its height: how big the person looks while upright. */
export const torsoHeight = (p) => (p[HIPS[0]].y + p[HIPS[1]].y - p[SHOULDERS[0]].y - p[SHOULDERS[1]].y) / 2;

/**
 * Camera tilt in degrees for a standing person, the way the pipeline measures it: ankles to shoulders in
 * world axes (y down, z away from the camera). pitch > 0: the camera looks up.
 */
export function cameraTilt(world) {
  const up = ["x", "y", "z"].map(
    (k) => world[SHOULDERS[0]][k] + world[SHOULDERS[1]][k] - world[ANKLES[0]][k] - world[ANKLES[1]][k],
  );
  const length = Math.hypot(...up);
  const [x, y, z] = up.map((v) => v / length);
  const degrees = (v) => (v * 180) / Math.PI;
  return {
    total: degrees(Math.acos(Math.max(-1, Math.min(1, -y)))),
    pitch: degrees(Math.asin(z)),
    roll: degrees(Math.asin(x)),
  };
}

const TILT_FORWARD = problem("tilt_forward", "Tilt the laptop screen forward a little");
const TILT_BACK = problem("tilt_back", "Tilt the laptop screen back a little");
const LEVEL = problem("level", "Put the laptop on a level table");

/**
 * One instruction at a time, or ok. The whole body must be in view, with the hips near the middle of the
 * picture: the words and buttons sit in the corners, so someone off to one side would be hidden behind them.
 */
export function checkFraming(result) {
  const people = result.landmarks.length;
  if (people === 0) return problem("none", "Step in front of the camera");
  if (people > 1) return problem("many", "Only one person in view, please");

  const p = result.landmarks[0];
  if (!seen(p[NOSE]) || !SHOULDERS.every((i) => seen(p[i])))
    return problem("head", "Step back a little so we can see your head");
  if (![...HIPS, ...KNEES, ...ANKLES].every((i) => seen(p[i])))
    return problem("feet", "Step back a little so we can see your feet");

  const head = p[NOSE].y - HEAD_ABOVE_NOSE * torsoHeight(p);
  const feet = Math.max(p[ANKLES[0]].y, p[ANKLES[1]].y);
  if (feet - head > MAX_BODY) return problem("close", "Step back a little so we can see all of you");
  const xs = BODY.map((i) => p[i].x);
  if (Math.min(...xs) < EDGE) return problem("left", "Take a small step to your left");
  if (Math.max(...xs) > 1 - EDGE) return problem("right", "Take a small step to your right");
  if (feet - head < MIN_BODY) return problem("far", "Come one step closer");
  const hips = (p[HIPS[0]].x + p[HIPS[1]].x) / 2;
  if (hips < MIDDLE[0]) return problem("left", "Take a small step to your left, to the middle");
  if (hips > MIDDLE[1]) return problem("right", "Take a small step to your right, to the middle");
  // They would fit, but the camera points too high or too low.
  if (feet > 1 - EDGE) return TILT_FORWARD;
  if (head < EDGE) return TILT_BACK;

  // Leaning or sitting would look like a tilted camera, so check the angle only while they stand.
  const world = result.worldLandmarks?.[0];
  if (world && kneeAngle(world) > STANDING_MIN_DEG) {
    const tilt = cameraTilt(world);
    if (tilt.total > MAX_TILT_DEG) {
      if (Math.abs(tilt.roll) > Math.abs(tilt.pitch)) return LEVEL;
      return tilt.pitch > 0 ? TILT_FORWARD : TILT_BACK;
    }
  }
  return { ok: true, code: "ok", message: "I can see you" };
}

const STILL_LIMIT = 0.04; // how far the hips may drift (fraction of the picture)
const STILL_SIZE_LIMIT = 0.12; // how much bigger or smaller they may look: walking in is not standing still

/** Where one person stands in the picture and how big they look, from their image landmarks. */
export const spotOf = (p) => ({
  x: (p[HIPS[0]].x + p[HIPS[1]].x) / 2,
  y: (p[HIPS[0]].y + p[HIPS[1]].y) / 2,
  torso: torsoHeight(p),
  feet: ANKLES.every((i) => seen(p[i]))
    ? { x: (p[ANKLES[0]].x + p[ANKLES[1]].x) / 2, y: (p[ANKLES[0]].y + p[ANKLES[1]].y) / 2 }
    : null,
});
export const stoodStill = (from, now) =>
  Math.hypot(now.x - from.x, now.y - from.y) <= STILL_LIMIT && Math.abs(now.torso / from.torso - 1) <= STILL_SIZE_LIMIT;

export const TOO_DARK = { ok: false, code: "dark", message: "Turn on a light, or open the curtains" };
export const DARK_LEVEL = 0.15;

let probe = null;

/** Average brightness of the video, 0 (black) to 1 (white), from a tiny 16x9 sample. */
export function measureBrightness(video) {
  if (!video || video.readyState < 2) return 1;
  probe ??= Object.assign(document.createElement("canvas"), { width: 16, height: 9 });
  const context = probe.getContext("2d", { willReadFrequently: true });
  context.drawImage(video, 0, 0, 16, 9);
  const data = context.getImageData(0, 0, 16, 9).data;
  let sum = 0;
  for (let i = 0; i < data.length; i += 4) sum += 0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2];
  return sum / (data.length / 4) / 255;
}
