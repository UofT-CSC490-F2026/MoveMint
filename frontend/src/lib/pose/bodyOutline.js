// @ts-check
// The outline a person stands inside. It follows them left and right; its height is fixed.
const HEAD = 0.12; // top of the head and soles of the feet, as fractions of the picture height
const FEET = 0.9;

// Half of the body from neck to crotch, as [across, down] fractions of body height, then mirrored.
const HALF = [
  [0.035, 0.15],
  [0.12, 0.18],
  [0.15, 0.25],
  [0.165, 0.5],
  [0.13, 0.51],
  [0.105, 0.3],
  [0.1, 0.5],
  [0.1, 0.75],
  [0.085, 1],
  [0.02, 1],
  [0.012, 0.55],
];

/** Where to draw it: hip middle of the only person in view (kept inside the picture), else the middle. */
export function outlineCentre(result) {
  if (result.landmarks.length !== 1) return 0.5;
  const [left, right] = [result.landmarks[0][23], result.landmarks[0][24]];
  return Math.min(0.9, Math.max(0.1, (left.x + right.x) / 2));
}

/** { head: { x, y, radius }, body: [[x, y], …] } in pixels. */
export function bodyOutline(centre, width, height) {
  const size = (FEET - HEAD) * height;
  const at = ([x, y]) => [centre * width + x * size, HEAD * height + y * size];
  const [headX, headY] = at([0, 0.075]);
  return {
    head: { x: headX, y: headY, radius: 0.07 * size },
    body: [...HALF.map(at), ...[...HALF].reverse().map(([x, y]) => at([-x, y]))],
  };
}
