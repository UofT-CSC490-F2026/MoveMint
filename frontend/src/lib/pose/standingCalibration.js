// @ts-check
// Match the visibility and stillness checks in data_pipeline/shared/calibration.py.
// The image-space stillness check alone cannot see unstable world-depth tracking.
const JOINTS = [11, 12, 23, 24, 25, 26, 27, 28];
const failure = (status, message) => ({ ok: false, status, message });

export function checkStandingCalibration(frames) {
  if (frames.length < 15) return failure("too_few_frames", "Hold still for a moment longer");
  const visible = frames.filter(
    ({ n_poses, world }) =>
      n_poses === 1 &&
      world?.length === 33 &&
      world.every((p) => p?.slice(0, 3).every(Number.isFinite)) &&
      JOINTS.every((j) => (world[j][3] ?? 1) >= 0.5),
  );
  if (visible.length / frames.length < 0.9) {
    return failure("joints_not_visible", "Keep your whole body visible while the camera settles");
  }
  // The server hip-centres every frame before measuring population standard deviation.
  const spread = (joints) => {
    const centres = visible.map(({ world: p }) =>
      [0, 1, 2].map((axis) => (p[joints[0]][axis] + p[joints[1]][axis] - p[23][axis] - p[24][axis]) / 2),
    );
    const means = [0, 1, 2].map((axis) => centres.reduce((sum, p) => sum + p[axis], 0) / centres.length);
    return Math.sqrt(
      centres.reduce((sum, p) => sum + p.reduce((s, v, axis) => s + (v - means[axis]) ** 2, 0), 0) / centres.length,
    );
  };
  const motionStdM = Math.max(spread([11, 12]), spread([27, 28]));
  if (motionStdM > 0.05) return { ...failure("not_still", "Hold still while the camera settles"), motionStdM };
  return { ok: true, status: "ok", motionStdM };
}
