// Prototype, camera-session-only detector. Image motion is scaled by standing torso
// length; hip-centred world coordinates cannot measure global vertical travel.
export const FALL_POINTS = { 11: "L shoulder", 12: "R shoulder", 23: "L hip", 24: "R hip" };
export const FALL_LIMITS = { minVisibility: 0.6, maxUprightTilt: 35, minFallTilt: 65, minDrop: 0.65, minSpeed: 0.8, holdMs: 1000 };

// inspect() returns what the last update() saw and why it did or did not move toward a fall.
// It is for the debug overlay only; detection does not depend on it.
export function createFallDetector() {
  let history = [];
  let candidate = null;
  let lastTime = null;
  let triggered = false;
  let info = { reason: "waiting" };
  const reset = () => { history = []; candidate = null; lastTime = null; triggered = false; info = { reason: "reset" }; };
  return {
    reset,
    inspect: () => info,
    update(result, now, aspect = 16 / 9) {
      if (triggered) { info = { ...info, reason: "already_triggered" }; return null; }
      if (!Number.isFinite(now)) { info = { reason: "bad_time" }; return null; }
      let gap = false;
      if (lastTime !== null && (now <= lastTime || now - lastTime > 500)) {
        history = []; candidate = null; gap = true;
      }
      const frameGapMs = lastTime === null ? null : now - lastTime;
      lastTime = now;
      const people = result?.landmarks?.length ?? 0;
      const p = people === 1 ? result.landmarks[0] : null;
      const visibility = Object.fromEntries(Object.keys(FALL_POINTS).map((i) =>
        [i, p?.[i] ? Math.min(p[i].visibility ?? 0, p[i].presence ?? 1) : null]));
      const valid = p && [11, 12, 23, 24].every((i) =>
        p[i] && Number.isFinite(p[i].x) && Number.isFinite(p[i].y) &&
        (p[i].visibility ?? 0) >= 0.6 && (p[i].presence ?? 1) >= 0.6);
      // Disappearance alone is unknown, never proof of a fall.
      if (!valid) {
        candidate = null; history = [];
        info = { reason: people === 0 ? "no_person" : people > 1 ? "several_people" : "low_visibility",
                 visibility, frameGapMs, historyCleared: true };
        return null;
      }
      const hip = { x: (p[23].x + p[24].x) / 2, y: (p[23].y + p[24].y) / 2 };
      const shoulder = { x: (p[11].x + p[12].x) / 2, y: (p[11].y + p[12].y) / 2 };
      const dx = (shoulder.x - hip.x) * aspect;
      const dy = shoulder.y - hip.y;
      const torso = Math.hypot(dx, dy);
      if (torso < 0.025) {
        history = []; candidate = null;
        info = { reason: "torso_too_small", visibility, frameGapMs, torso, historyCleared: true };
        return null;
      }
      const tilt = Math.atan2(Math.abs(dx), -dy) * 180 / Math.PI;
      history = history.filter((s) => now - s.at <= 1200);
      const prior = history.findLast((s) => now - s.at >= 150 && s.tilt < 35);
      const drop = prior ? (hip.y - prior.y) / prior.torso : null;
      const speed = prior ? drop / ((now - prior.at) / 1000) : null;
      info = { reason: gap ? "frame_gap" : "", visibility, frameGapMs, torso, tilt, drop, speed,
               upright: Boolean(prior), historyFrames: history.length, historyCleared: gap };
      if (!candidate) {
        if (!prior) info.reason ||= "no_upright_frame";
        else if (tilt <= 65) info.reason ||= "tilt_too_low";
        else if (drop <= 0.65) info.reason ||= "drop_too_small";
        else if (speed <= 0.8) info.reason ||= "drop_too_slow";
      }
      if (!candidate && prior && tilt > 65 && drop > 0.65 && speed > 0.8) {
        candidate = { at: now, baselineY: prior.y, torso: prior.torso };
      }
      if (candidate) {
        const lowered = (hip.y - candidate.baselineY) / candidate.torso > 0.55;
        if (tilt <= 60 || !lowered) {
          candidate = null;
          info.reason = tilt <= 60 ? "candidate_lost_tilt" : "candidate_lost_drop";
        } else if (now - candidate.at >= 1000) {
          triggered = true;
          info.reason = "fall";
          return { type: "suspected_fall", detectedAtMs: now };
        } else {
          info.reason = "holding";
          info.heldMs = now - candidate.at;
        }
      }
      history.push({ at: now, y: hip.y, torso, tilt });
      return null;
    },
  };
}
