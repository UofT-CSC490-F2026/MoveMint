import { useEffect, useState } from "react";
import { FALL_LIMITS, FALL_POINTS } from "../../lib/fallDetection.js";

// Developer-only view of the fall detector, turned on with ?debugFall=1 in the URL.
// Frames arrive far faster than anyone can read, so it also keeps the peaks of the last few
// seconds and how often each check blocked detection. Every change of reason is logged to the
// console as well, so a pretend fall can be read back afterwards.

const WINDOW_MS = 3000;

export function fallDebugEnabled() {
  try {
    return new URLSearchParams(window.location.search).has("debugFall");
  } catch {
    return false;
  }
}

/** Keeps the recent frames of the detector. push() once per pose result; summary() for the overlay. */
export function createFallDebugLog({ log = console.debug } = {}) {
  let frames = [];
  let lastReason = null;
  return {
    push(gate, info, now) {
      const reason = gate ?? info?.reason ?? "";
      frames.push({ at: now, gate, reason, ...(gate ? {} : info) });
      frames = frames.filter((f) => now - f.at <= WINDOW_MS);
      if (reason !== lastReason) {
        lastReason = reason;
        log?.("[fall]", reason, gate ? "" : round(info));
      }
    },
    summary() {
      const latest = frames.at(-1) ?? null;
      const active = frames.filter((f) => !f.gate);
      const max = (key) => {
        const values = active.map((f) => f[key]).filter(Number.isFinite);
        return values.length ? Math.max(...values) : null;
      };
      const minVis = Object.fromEntries(Object.keys(FALL_POINTS).map((i) => {
        const values = active.map((f) => f.visibility?.[i]).filter(Number.isFinite);
        return [i, values.length ? Math.min(...values) : null];
      }));
      const reasons = {};
      for (const f of frames) reasons[f.reason] = (reasons[f.reason] ?? 0) + 1;
      return { latest, frames: frames.length, peaks: { tilt: max("tilt"), drop: max("drop"), speed: max("speed"), heldMs: max("heldMs") },
               minVis, resets: active.filter((f) => f.historyCleared).length, reasons };
    },
    clear() { frames = []; lastReason = null; },
  };
}

function round(info) {
  if (!info) return info;
  const out = {};
  for (const [k, v] of Object.entries(info)) {
    out[k] = typeof v === "number" ? Math.round(v * 100) / 100
      : v && typeof v === "object" ? round(v) : v;
  }
  return out;
}

const fmt = (v, digits = 2) => (Number.isFinite(v) ? v.toFixed(digits) : "–");

function Row({ label, value, limit, pass }) {
  return (
    <tr>
      <td className="pr-3">{label}</td>
      <td className={`pr-3 text-right tabular ${pass === undefined ? "" : pass ? "text-mint" : "text-vermilion"}`}>{value}</td>
      <td className="text-ink-soft">{limit}</td>
    </tr>
  );
}

/** The overlay itself: reads the log a few times a second instead of re-rendering on every frame. */
export default function FallDebug({ log }) {
  const [s, setS] = useState(() => log.summary());
  useEffect(() => {
    const timer = setInterval(() => setS(log.summary()), 150);
    return () => clearInterval(timer);
  }, [log]);
  const f = s.latest ?? {};
  const L = FALL_LIMITS;
  return (
    <div data-testid="fall-debug" aria-hidden="true"
      className="absolute left-4 top-1/2 z-10 max-w-[34%] -translate-y-1/2 rounded-control border-2 border-ink bg-ground p-3 font-mono text-sm text-ink">
      <p className="font-bold">Fall detector · {f.gate ? `off (${f.gate})` : f.reason || "watching"}</p>
      <table className="mt-1">
        <tbody>
          <Row label="tilt °" value={fmt(f.tilt, 0)} limit={`> ${L.minFallTilt} (upright < ${L.maxUprightTilt})`} pass={Number.isFinite(f.tilt) ? f.tilt > L.minFallTilt : undefined} />
          <Row label="hip drop" value={fmt(f.drop)} limit={`> ${L.minDrop} torso`} pass={Number.isFinite(f.drop) ? f.drop > L.minDrop : undefined} />
          <Row label="speed /s" value={fmt(f.speed)} limit={`> ${L.minSpeed}`} pass={Number.isFinite(f.speed) ? f.speed > L.minSpeed : undefined} />
          <Row label="held ms" value={fmt(f.heldMs, 0)} limit={`≥ ${L.holdMs}`} />
          <Row label="upright ref" value={f.upright === undefined ? "–" : f.upright ? "yes" : "no"} limit="needed" pass={f.upright} />
          <Row label="frame gap" value={fmt(f.frameGapMs, 0)} limit="≤ 500 ms" pass={Number.isFinite(f.frameGapMs) ? f.frameGapMs <= 500 : undefined} />
          {Object.entries(FALL_POINTS).map(([i, name]) => (
            <Row key={i} label={name} value={fmt(f.visibility?.[i])} limit={`≥ ${L.minVisibility}`}
              pass={Number.isFinite(f.visibility?.[i]) ? f.visibility[i] >= L.minVisibility : undefined} />
          ))}
        </tbody>
      </table>
      <p className="mt-2 font-bold">Last 3 s ({s.frames} frames)</p>
      <p>peak tilt {fmt(s.peaks.tilt, 0)}° · drop {fmt(s.peaks.drop)} · speed {fmt(s.peaks.speed)} · held {fmt(s.peaks.heldMs, 0)}</p>
      <p>lowest vis {Object.entries(FALL_POINTS).map(([i, name]) => `${name.replace(" shoulder", "S").replace(" hip", "H")} ${fmt(s.minVis[i])}`).join(" · ")}</p>
      <p>history wiped {s.resets}×</p>
      <p className="break-words">{Object.entries(s.reasons).sort((a, b) => b[1] - a[1]).map(([r, n]) => `${r || "ok"} ${n}`).join(" · ")}</p>
    </div>
  );
}
