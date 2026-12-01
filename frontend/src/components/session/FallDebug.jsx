import { useEffect, useState } from "react";
import { FALL_LIMITS, FALL_POINTS } from "@/lib/pose/fallDetection.js";
import { DEBUG_SWITCHES } from "@/config.js";

// Developer-only view of the fall detector, turned on with ?debugFall=1 in the URL (npm run dev only;
// production builds ignore it, see config.js).
// Frames arrive far faster than anyone can read, so it also keeps the peaks of the last few
// seconds and how often each check blocked detection. Every change of reason is logged to the
// console as well, so a pretend fall can be read back afterwards.

const WINDOW_MS = 3000;

export function fallDebugEnabled() {
  if (!DEBUG_SWITCHES) return false;
  try {
    return new URLSearchParams(window.location.search).has("debugFall");
  } catch {
    return false;
  }
}

/** Keeps the recent frames of the detector. push() once per pose result; summary() for the overlay. */
// console.log, not console.debug: Chrome hides debug lines unless "Verbose" is ticked.
export function createFallDebugLog({ log = console.log } = {}) {
  let frames = [];
  let lastReason = null;
  let lastLogAt = -Infinity;
  return {
    push(gate, info, now) {
      const reason = gate ?? info?.reason ?? "";
      frames.push({ at: now, gate, reason, ...(gate ? {} : info) });
      frames = frames.filter((f) => now - f.at <= WINDOW_MS);
      // Each change of reason, and every 2 s anyway so a long stretch of one reason still shows its numbers.
      if (reason !== lastReason || now - lastLogAt >= 2000) {
        lastReason = reason;
        lastLogAt = now;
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
      const minVis = Object.fromEntries(
        Object.keys(FALL_POINTS).map((i) => {
          const values = active.map((f) => f.visibility?.[i]).filter(Number.isFinite);
          return [i, values.length ? Math.min(...values) : null];
        }),
      );
      const reasons = {};
      for (const f of frames) reasons[f.reason] = (reasons[f.reason] ?? 0) + 1;
      return {
        latest,
        frames: frames.length,
        peaks: {
          tilt: max("tilt"),
          drop: max("drop"),
          speed: max("speed"),
          heldMs: max("heldMs"),
          lyingMs: max("lyingMs"),
        },
        minVis,
        resets: active.filter((f) => f.historyCleared).length,
        skipped: active.filter((f) => f.tolerated).length,
        reasons,
      };
    },
    clear() {
      frames = [];
      lastReason = null;
    },
  };
}

function round(info) {
  if (!info) return info;
  const out = {};
  for (const [k, v] of Object.entries(info)) {
    out[k] = typeof v === "number" ? Math.round(v * 100) / 100 : v && typeof v === "object" ? round(v) : v;
  }
  return out;
}

const fmt = (v, digits = 2) => (Number.isFinite(v) ? v.toFixed(digits) : "–");

function Row({ label, value, limit, pass }) {
  return (
    <tr>
      <td className="pr-3">{label}</td>
      <td className={`pr-3 text-right tabular ${pass === undefined ? "" : pass ? "text-mint" : "text-vermilion"}`}>
        {value}
      </td>
      <td className="text-ink-soft">{limit}</td>
    </tr>
  );
}

/** The overlay itself: reads the log a few times a second instead of re-rendering on every frame. */
export default function FallDebug({ log, timing = () => null, delegate = () => null }) {
  const [s, setS] = useState(() => log.summary());
  const [t, setT] = useState(null);
  useEffect(() => {
    const timer = setInterval(() => {
      setS(log.summary());
      setT(timing());
    }, 150);
    return () => clearInterval(timer);
  }, [log, timing]);
  const f = s.latest ?? {};
  const L = FALL_LIMITS;
  return (
    <div
      data-testid="fall-debug"
      aria-hidden="true"
      className="absolute left-4 top-1/2 z-10 max-w-[34%] -translate-y-1/2 rounded-control border-2 border-ink bg-ground p-3 font-mono text-sm text-ink"
    >
      {t && (
        <p>
          Pose detection ({delegate() ?? "?"}): {fmt(t.averageMs, 0)} ms average, {fmt(t.slowMs, 0)} ms slowest 5%
          {t.slowMs > 33 ? " · slower than the camera (30/s)" : ""}
        </p>
      )}
      <p className="font-bold">
        Fall detector · {f.gate ? `off (${f.gate})` : f.reason || "watching"}
        {f.tolerated ? " (skipped)" : ""}
        {f.trigger ? ` · ${f.trigger}` : ""}
      </p>
      <table className="mt-1">
        <tbody>
          <Row
            label="tilt °"
            value={fmt(f.tilt, 0)}
            limit={`> ${L.minFallTilt} (upright < ${L.maxUprightTilt})`}
            pass={Number.isFinite(f.tilt) ? f.tilt > L.minFallTilt : undefined}
          />
          <Row
            label="hip drop"
            value={fmt(f.drop)}
            limit={`> ${L.minDrop} torso`}
            pass={Number.isFinite(f.drop) ? f.drop > L.minDrop : undefined}
          />
          <Row
            label="speed /s"
            value={fmt(f.speed)}
            limit={`> ${L.minSpeed}`}
            pass={Number.isFinite(f.speed) ? f.speed > L.minSpeed : undefined}
          />
          <Row label="held ms" value={fmt(f.heldMs, 0)} limit={`≥ ${L.holdMs}`} />
          <Row
            label="upright ref"
            value={f.upright === undefined ? "–" : f.upright ? "yes" : "no"}
            limit="fast drop"
            pass={f.upright}
          />
          <Row
            label="upright ago"
            value={fmt(f.uprightAgoMs, 0)}
            limit={`≤ ${L.uprightRecentMs} ms`}
            pass={Number.isFinite(f.uprightAgoMs) ? f.uprightAgoMs <= L.uprightRecentMs : undefined}
          />
          <Row
            label="torso/stand"
            value={fmt(f.torsoRatio)}
            limit={`< ${L.shortRatio} counts if tilt > ${L.shortTilt}`}
            pass={Number.isFinite(f.torsoRatio) ? f.torsoRatio < L.shortRatio : undefined}
          />
          <Row
            label="below stand"
            value={fmt(f.lyingDrop)}
            limit={`> ${L.lyingDrop} torso`}
            pass={Number.isFinite(f.lyingDrop) ? f.lyingDrop > L.lyingDrop : undefined}
          />
          <Row label="lying ms" value={fmt(f.lyingMs, 0)} limit={`≥ ${f.lyingNeedMs ?? L.lyingHoldMs}`} />
          <Row
            label="went down"
            value={f.wentDown === undefined ? "–" : f.wentDown ? "yes" : "no"}
            limit="for unseen"
            pass={f.wentDown}
          />
          <Row label="unseen ms" value={fmt(f.unseenMs, 0)} limit={`≥ ${L.lostMs} after down`} />
          <Row
            label="frame gap"
            value={fmt(f.frameGapMs, 0)}
            limit={`≤ ${L.staleMs} ms`}
            pass={Number.isFinite(f.frameGapMs) ? f.frameGapMs <= L.staleMs : undefined}
          />
          {Object.entries(FALL_POINTS).map(([i, name]) => (
            <Row
              key={i}
              label={name}
              value={fmt(f.visibility?.[i])}
              limit={`≥ ${L.minVisibility}`}
              pass={Number.isFinite(f.visibility?.[i]) ? f.visibility[i] >= L.minVisibility : undefined}
            />
          ))}
        </tbody>
      </table>
      <p className="mt-2 font-bold">Last 3 s ({s.frames} frames)</p>
      <p>
        peak tilt {fmt(s.peaks.tilt, 0)}° · drop {fmt(s.peaks.drop)} · speed {fmt(s.peaks.speed)} · held{" "}
        {fmt(s.peaks.heldMs, 0)} · lying {fmt(s.peaks.lyingMs, 0)}
      </p>
      <p>
        lowest vis{" "}
        {Object.entries(FALL_POINTS)
          .map(([i, name]) => `${name.replace(" shoulder", "S").replace(" hip", "H")} ${fmt(s.minVis[i])}`)
          .join(" · ")}
      </p>
      <p>
        history wiped {s.resets}× · dropouts skipped {s.skipped}×
      </p>
      <p className="break-words">
        {Object.entries(s.reasons)
          .sort((a, b) => b[1] - a[1])
          .map(([r, n]) => `${r || "ok"} ${n}`)
          .join(" · ")}
      </p>
    </div>
  );
}
