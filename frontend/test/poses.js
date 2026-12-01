// Made-up MediaPipe results for tests: one person, facing the camera, with a chosen knee angle.
const point = (x, y, z = 0) => ({ x, y, z, visibility: 1, presence: 1 });

/**
 * { landmarks, worldLandmarks } with the knee bent to `knee` degrees, hips at image x `hipX`.
 * size: how big they look, around the picture's middle (walking closer).
 * hand: one hand above the head; hands: both hands above the head.
 */
export function pose({ knee = 170, hipX = 0.5, hipY = 0.5, size = 1, hand = false, hands = false } = {}) {
  const image = Array.from({ length: 33 }, () => point(hipX, hipY));
  image[0] = point(hipX, 0.15); // nose
  image[11] = point(hipX - 0.06, 0.25);
  image[12] = point(hipX + 0.06, 0.25);
  image[23] = point(hipX - 0.04, hipY);
  image[24] = point(hipX + 0.04, hipY);
  image[25] = point(hipX - 0.04, 0.68);
  image[26] = point(hipX + 0.04, 0.68);
  image[27] = point(hipX - 0.04, 0.85);
  image[28] = point(hipX + 0.04, 0.85);

  if (hands) image[15] = point(hipX - 0.05, 0.04);
  if (hand || hands) image[16] = point(hipX + 0.05, 0.04);
  for (const p of image) {
    p.x = hipX + (p.x - hipX) * size;
    p.y = 0.5 + (p.y - 0.5) * size;
  }

  // World landmarks (metres, hip-centred, y down): thigh and shank 0.45 m, knee angle `knee`.
  const rad = (knee * Math.PI) / 180;
  const world = Array.from({ length: 33 }, () => point(0, 0));
  for (const [hip, kneeIndex, ankle, side] of [
    [23, 25, 27, -0.1],
    [24, 26, 28, 0.1],
  ]) {
    world[hip] = point(side, 0);
    world[kneeIndex] = point(side, 0.45);
    world[ankle] = point(side + 0.45 * Math.sin(rad), 0.45 - 0.45 * Math.cos(rad));
  }
  return { landmarks: [image], worldLandmarks: [world] };
}

export const nobody = () => ({ landmarks: [], worldLandmarks: [] });
