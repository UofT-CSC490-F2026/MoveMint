// "Where to stand" checks for the camera setup step, from MediaPipe image landmarks (0 to 1).
// Directions are from the patient's point of view: the camera's left is the patient's right.

const VISIBLE = 0.5;
const EDGE = 0.02;
const NOSE = 0;
const SHOULDERS = [11, 12];
const HIPS = [23, 24];
const ANKLES = [27, 28];

const inView = (point) =>
  Boolean(point) &&
  (point.visibility ?? 1) >= VISIBLE &&
  point.x > EDGE &&
  point.x < 1 - EDGE &&
  point.y > EDGE &&
  point.y < 1 - EDGE;

/** One instruction at a time, or ok. */
export function checkFraming(result) {
  const people = result.landmarks.length;
  if (people === 0) return { ok: false, code: "none", message: "Step in front of the camera" };
  if (people > 1) return { ok: false, code: "many", message: "Only one person in view, please" };

  const p = result.landmarks[0];
  if (!inView(p[NOSE]) || !SHOULDERS.every((i) => inView(p[i]))) {
    return { ok: false, code: "head", message: "Step back a little so we can see your head" };
  }
  if (!HIPS.every((i) => inView(p[i])) || !ANKLES.every((i) => inView(p[i]))) {
    return { ok: false, code: "feet", message: "Step back a little so we can see your feet" };
  }
  const top = p[NOSE].y;
  const bottom = Math.max(p[ANKLES[0]].y, p[ANKLES[1]].y);
  if (bottom - top < 0.4) return { ok: false, code: "far", message: "Come one step closer" };

  const middle = (p[HIPS[0]].x + p[HIPS[1]].x) / 2;
  if (middle < 0.3) return { ok: false, code: "left", message: "Take a small step to your left" };
  if (middle > 0.7) return { ok: false, code: "right", message: "Take a small step to your right" };

  return { ok: true, code: "ok", message: "I can see you" };
}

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
