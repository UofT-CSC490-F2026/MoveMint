// @ts-check
// Prototype, camera-session-only detector. Image motion is scaled by standing torso
// length; hip-centred world coordinates cannot measure global vertical travel.
//
// Two ways to flag a possible fall, both needing the person to be seen lying after being seen upright:
// - fast_drop: a fast hip drop with the torso tipped over, held for holdMs.
// - lying_after_upright: upright within uprightRecentMs, then lying for lyingHoldMs (shortLyingHoldMs when
//   mostly the weaker foreshortened posture), with the hips lower
//   than the standing reference: the highest upright hips in the last standingWindowMs. Not the last upright
//   frame, which may be kneeling or sitting (already low) just before lying down.
//   This catches falls whose descent the camera missed and slow, slumping falls.
//   Lying partly toward or away from the camera looks less tilted but shorter, so a clearly shortened torso
//   (vs standing) counts as lying at a lower tilt. A forward lean in the chair shortens the torso without
//   tilting it, and a sideways lean tilts it without shortening it, so neither alone is enough.
//   Lying straight toward or away from the camera can look barely tilted (15-25 degrees) but much
//   shorter; that counts as lying at any tilt when the hips are also far below standing (flatDrop). A
//   forward lean in the chair reaches that only for a moment, so it is held for shortLyingHoldMs.
//   Brief moments that don't look like lying (up to lyingGapMs) don't restart the count, and moments
//   not seen at all (up to lostMs) don't either: the count carries on, and the first frame seen again
//   must still look like lying.
// - lost_after_going_down: seen going down (hips below standing, and tipped over or foreshortened), then
//   not seen properly for lostMs. On the floor, someone is often too low, too far or behind the chair to
//   track. This one goes to the same "Are you okay?" check-in, which can be answered by voice from
//   out of view; disappearing without first going down never counts.
// Pose tracking flickers while someone is on the floor (no person, two people), so frames like that
// are skipped for up to dropoutMs instead of starting over. A "person" far bigger than the standing
// reference (maxTorsoRatio) is a mistaken detection and counts as not seen.
export const FALL_POINTS = { 11: "L shoulder", 12: "R shoulder", 23: "L hip", 24: "R hip" };
export const FALL_LIMITS = {
  minVisibility: 0.5,
  maxUprightTilt: 35,
  minFallTilt: 65,
  keepFallTilt: 60,
  minDrop: 0.65,
  minSpeed: 0.8,
  holdMs: 1000,
  dropoutMs: 500,
  staleMs: 500,
  uprightRecentMs: 10000,
  standingWindowMs: 15000,
  lyingDrop: 0.3,
  lyingGapMs: 500,
  // How long lying must last. In the recorded normal sit-to-stand sessions (scripts/fall-replay.js), the
  // longest lying-like moment was a 1.1 s foreshortened lean in the chair; that posture gets extra margin.
  lyingHoldMs: 2000,
  shortLyingHoldMs: 3000,
  // Lying seen at a lower tilt when the torso looks this much shorter than standing; "keep" values
  // are looser so a posture near the limit doesn't flicker in and out.
  shortTilt: 40,
  shortRatio: 0.75,
  keepShortTilt: 35,
  keepShortRatio: 0.8,
  // Lying at any tilt: torso this much shorter than standing and hips this far below it (in standing torso
  // lengths). In the recorded sit-to-stand sessions this lasted at most 0.1 s (1.0 s in UR Fall everyday activities).
  flatRatio: 0.6,
  flatDrop: 0.8,
  keepFlatRatio: 0.65,
  keepFlatDrop: 0.7,
  // Going down before being lost: below standing by lyingDrop, and tilted past downTilt or shorter than
  // downRatio of standing; lost for lostMs within downBeforeLostMs of that.
  downTilt: 35,
  downRatio: 0.6,
  downBeforeLostMs: 2000,
  lostMs: 10000,
  maxTorsoRatio: 2.5,
};
const L = FALL_LIMITS;

function looksLying(tilt, ratio, drop, keep) {
  return keep
    ? tilt > L.keepFallTilt ||
        (tilt > L.keepShortTilt && ratio < L.keepShortRatio) ||
        (ratio < L.keepFlatRatio && drop > L.keepFlatDrop)
    : tilt > L.minFallTilt ||
        (tilt > L.shortTilt && ratio < L.shortRatio) ||
        (ratio < L.flatRatio && drop > L.flatDrop);
}

// inspect() returns what the last update() saw and why it did or did not move toward a fall.
// It is for the debug overlay only; detection does not depend on it.
export function createFallDetector() {
  let history = [];
  let candidate = null; // fast_drop in progress
  let lying = null; // lying_after_upright in progress
  let uprights = []; // upright frames in the last standingWindowMs
  let wentDown = null; // the last frame that looked like going down, until seen standing again
  let lastTime = null;
  let lastValidAt = null;
  let triggered = false;
  let info = { reason: "waiting" };
  const forgetMotion = () => {
    history = [];
    candidate = null;
    lying = null;
  };
  const reset = () => {
    forgetMotion();
    uprights = [];
    wentDown = null;
    lastTime = null;
    lastValidAt = null;
    triggered = false;
    info = { reason: "reset" };
  };
  const fire = (trigger, now) => {
    triggered = true;
    info.reason = "fall";
    info.trigger = trigger;
    return { type: "suspected_fall", trigger, detectedAtMs: now };
  };
  return {
    reset,
    inspect: () => info,
    update(result, now, aspect = 16 / 9) {
      if (triggered) {
        info = { ...info, reason: "already_triggered" };
        return null;
      }
      if (!Number.isFinite(now)) {
        info = { reason: "bad_time" };
        return null;
      }
      // A stalled or out-of-order stream: what came before no longer describes this person.
      let stale = false;
      if (lastTime !== null && (now <= lastTime || now - lastTime > L.staleMs)) {
        forgetMotion();
        uprights = [];
        wentDown = null;
        lastValidAt = null;
        stale = true;
      }
      const frameGapMs = lastTime === null ? null : now - lastTime;
      lastTime = now;
      const people = result?.landmarks?.length ?? 0;
      const p = people === 1 ? result.landmarks[0] : null;
      const visibility = Object.fromEntries(
        Object.keys(FALL_POINTS).map((i) => [i, p?.[i] ? Math.min(p[i].visibility ?? 0, p[i].presence ?? 1) : null]),
      );
      const valid =
        p &&
        [11, 12, 23, 24].every(
          (i) =>
            p[i] &&
            Number.isFinite(p[i].x) &&
            Number.isFinite(p[i].y) &&
            (p[i].visibility ?? 0) >= L.minVisibility &&
            (p[i].presence ?? 1) >= L.minVisibility,
        );
      const hip = valid && { x: (p[23].x + p[24].x) / 2, y: (p[23].y + p[24].y) / 2 };
      const shoulder = valid && { x: (p[11].x + p[12].x) / 2, y: (p[11].y + p[12].y) / 2 };
      const dx = valid ? (shoulder.x - hip.x) * aspect : 0;
      const dy = valid ? shoulder.y - hip.y : 0;
      const torso = Math.hypot(dx, dy);

      // Disappearance alone is unknown, never proof of a fall: a skipped frame never advances a
      // fall, and only a fallen posture seen again afterwards can trigger one.
      const upright = uprights.at(-1) ?? null;
      const tallest = uprights.reduce((most, s) => Math.max(most, s.torso), 0);
      const oversized = valid && tallest > 0 && torso > L.maxTorsoRatio * tallest;
      if (!valid || torso < 0.025 || oversized) {
        const reason = !valid
          ? people === 0
            ? "no_person"
            : people > 1
              ? "several_people"
              : "low_visibility"
          : oversized
            ? "implausible_size"
            : "torso_too_small";
        const tolerated = !stale && lastValidAt !== null && now - lastValidAt <= L.dropoutMs;
        const unseenMs = lastValidAt === null ? null : now - lastValidAt;
        // A longer gap ends the fast-drop motion, but lying already seen is kept (up to lostMs): seen
        // lying again afterwards confirms it, seen any other way ends it.
        if (!tolerated) {
          history = [];
          candidate = null;
          if (lying && !(unseenMs < L.lostMs)) lying = null;
        }
        info = {
          reason,
          visibility,
          frameGapMs,
          torso: valid ? torso : undefined,
          tolerated,
          unseenMs,
          wentDown: Boolean(wentDown),
          historyCleared: !tolerated,
          uprightAgoMs: upright ? now - upright.at : null,
        };
        if (wentDown && unseenMs >= L.lostMs && lastValidAt - wentDown.at <= L.downBeforeLostMs) {
          return fire("lost_after_going_down", now);
        }
        return null;
      }
      lastValidAt = now;

      const tilt = (Math.atan2(Math.abs(dx), -dy) * 180) / Math.PI;
      history = history.filter((s) => now - s.at <= 1200);
      const prior = history.findLast((s) => now - s.at >= 150 && s.tilt < L.maxUprightTilt);
      const drop = prior ? (hip.y - prior.y) / prior.torso : null;
      const speed = prior ? drop / ((now - prior.at) / 1000) : null;
      uprights = uprights.filter((s) => now - s.at <= L.standingWindowMs);
      if (tilt < L.maxUprightTilt) uprights.push({ at: now, y: hip.y, torso });
      const last = uprights.at(-1) ?? null;
      const recentUpright = last && now - last.at <= L.uprightRecentMs ? last : null;
      // Highest hips (smallest image y) while upright: standing, not kneeling or sitting.
      const standing = uprights.reduce((best, s) => (!best || s.y < best.y ? s : best), null);
      const lyingDrop = standing ? (hip.y - standing.y) / standing.torso : null;
      const torsoRatio = standing ? torso / standing.torso : null;
      if (standing && recentUpright && lyingDrop > L.lyingDrop && (tilt > L.downTilt || torsoRatio < L.downRatio)) {
        wentDown = { at: now };
      } else if (tilt < L.maxUprightTilt && lyingDrop !== null && lyingDrop <= L.lyingDrop) {
        wentDown = null; // standing again
      }
      info = {
        reason: stale ? "frame_gap" : "",
        visibility,
        frameGapMs,
        torso,
        tilt,
        drop,
        speed,
        lyingDrop,
        torsoRatio,
        wentDown: Boolean(wentDown),
        unseenMs: 0,
        upright: Boolean(prior),
        uprightAgoMs: last ? now - last.at : null,
        historyFrames: history.length,
        historyCleared: stale,
      };

      // fast_drop
      if (!candidate && prior && tilt > L.minFallTilt && drop > L.minDrop && speed > L.minSpeed) {
        candidate = { at: now, baselineY: prior.y, torso: prior.torso };
      }
      if (candidate) {
        const lowered = (hip.y - candidate.baselineY) / candidate.torso > 0.55;
        if (tilt <= L.keepFallTilt || !lowered) candidate = null;
        else if (now - candidate.at >= L.holdMs) return fire("fast_drop", now);
        else info.heldMs = now - candidate.at;
      }

      // lying_after_upright
      if (!lying && recentUpright && looksLying(tilt, torsoRatio, lyingDrop, false) && lyingDrop > L.lyingDrop) {
        lying = { since: now, seenAt: now, baselineY: standing.y, torso: standing.torso, frames: 0, tipped: 0 };
      }
      if (lying) {
        const loweredBy = (hip.y - lying.baselineY) / lying.torso;
        const still = loweredBy > L.lyingDrop && looksLying(tilt, torso / lying.torso, loweredBy, true);
        if (still) {
          lying.seenAt = now;
          lying.frames += 1;
          if (tilt > L.keepFallTilt) lying.tipped += 1;
        }
        // Clearly tipped over most of the time: lyingHoldMs. Mostly foreshortened: the longer shortLyingHoldMs.
        const needMs = lying && lying.tipped * 2 >= lying.frames ? L.lyingHoldMs : L.shortLyingHoldMs;
        if (!still && now - lying.seenAt > L.lyingGapMs) lying = null;
        else if (still && now - lying.since >= needMs) return fire("lying_after_upright", now);
        else {
          info.lyingMs = now - lying.since;
          info.lyingNeedMs = needMs;
        }
      }

      if (candidate) info.reason = "holding";
      else if (lying) info.reason = "lying_holding";
      // Tilted but neither started: with an upright reference, the hips are not low enough for either.
      else if (!info.reason) {
        info.reason = !recentUpright
          ? "no_upright_frame"
          : !looksLying(tilt, torsoRatio, lyingDrop, false)
            ? "tilt_too_low"
            : "drop_too_small";
      }
      history.push({ at: now, y: hip.y, torso, tilt });
      return null;
    },
  };
}
