// Prototype, camera-session-only detector. Image motion is scaled by standing torso
// length; hip-centred world coordinates cannot measure global vertical travel.
export function createFallDetector() {
  let history = [];
  let candidate = null;
  let lastTime = null;
  let triggered = false;
  const reset = () => { history = []; candidate = null; lastTime = null; triggered = false; };
  return {
    reset,
    update(result, now, aspect = 16 / 9) {
      if (triggered || !Number.isFinite(now)) return null;
      if (lastTime !== null && (now <= lastTime || now - lastTime > 500)) {
        history = []; candidate = null;
      }
      lastTime = now;
      const p = result?.landmarks?.length === 1 ? result.landmarks[0] : null;
      const valid = p && [11, 12, 23, 24].every((i) =>
        p[i] && Number.isFinite(p[i].x) && Number.isFinite(p[i].y) &&
        (p[i].visibility ?? 0) >= 0.6 && (p[i].presence ?? 1) >= 0.6);
      // Disappearance alone is unknown, never proof of a fall.
      if (!valid) { candidate = null; history = []; return null; }
      const hip = { x: (p[23].x + p[24].x) / 2, y: (p[23].y + p[24].y) / 2 };
      const shoulder = { x: (p[11].x + p[12].x) / 2, y: (p[11].y + p[12].y) / 2 };
      const dx = (shoulder.x - hip.x) * aspect;
      const dy = shoulder.y - hip.y;
      const torso = Math.hypot(dx, dy);
      if (torso < 0.025) { history = []; candidate = null; return null; }
      const tilt = Math.atan2(Math.abs(dx), -dy) * 180 / Math.PI;
      history = history.filter((s) => now - s.at <= 1200);
      const prior = history.findLast((s) => now - s.at >= 150 && s.tilt < 35);
      if (!candidate && prior && tilt > 65 &&
          (hip.y - prior.y) / prior.torso > 0.65 &&
          (hip.y - prior.y) / prior.torso / ((now - prior.at) / 1000) > 0.8) {
        candidate = { at: now, baselineY: prior.y, torso: prior.torso };
      }
      if (candidate) {
        const lowered = (hip.y - candidate.baselineY) / candidate.torso > 0.55;
        if (tilt <= 60 || !lowered) candidate = null;
        else if (now - candidate.at >= 1000) {
          triggered = true;
          return { type: "suspected_fall", detectedAtMs: now };
        }
      }
      history.push({ at: now, y: hip.y, torso, tilt });
      return null;
    },
  };
}
