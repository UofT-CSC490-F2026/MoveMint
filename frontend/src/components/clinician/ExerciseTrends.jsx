import { useId, useState } from "react";
import { getExerciseTrends } from "@/api/index.js";
import { getExercise } from "@/data/exercises.js";
import { LoadState } from "@/components/clinician/common.jsx";
import { formatDay } from "@/lib/format.js";
import { useLoad } from "@/hooks/useLoad.js";

const WEEKS = 12;
const UNIT_WORDS = { reps: "times", seconds: "seconds" };
const shortWeek = (day) => formatDay(day, { month: "short", day: "numeric" });
const format = (value) => (value === null || value === undefined ? "—" : String(value));

/**
 * "Each exercise over time": one small chart per exercise, the most done in one set (on one side)
 * each week, with every number in a table. Weeks with nothing saved show as gaps, never as zero.
 */
export default function ExerciseTrends({ patientId }) {
  const state = useLoad((signal) => getExerciseTrends(patientId, WEEKS, { signal }), [patientId]);

  return (
    <section aria-labelledby="exercise-trends-heading" className="flex flex-col gap-4">
      <h2 id="exercise-trends-heading" className="text-lg font-bold">
        Each exercise, last {WEEKS} weeks
      </h2>
      {state.status !== "ready" ? (
        <LoadState status={state.status} what="each exercise over time" onRetry={state.reload} />
      ) : state.data.exercises.length === 0 ? (
        <p className="text-ink-soft">No exercises planned or saved in these weeks.</p>
      ) : (
        <>
          <p className="text-sm text-ink-soft">
            Bars show the most done in one set (on one side) each week. A week with nothing saved is a gap, not zero.
          </p>
          <div className="flex flex-col divide-y divide-ink/15 border-t border-ink/15">
            {state.data.exercises.map((trend) => (
              <ExerciseTrend key={trend.exerciseId} trend={trend} />
            ))}
          </div>
        </>
      )}
    </section>
  );
}

function ExerciseTrend({ trend }) {
  const titleId = useId();
  const name = getExercise(trend.exerciseId)?.name ?? trend.exerciseId;
  const unit = UNIT_WORDS[trend.unit] ?? trend.unit;
  const saved = trend.weeks.filter((week) => week.sessions > 0);
  const latest = saved.at(-1);
  const first = saved[0];
  const hasLoad = trend.weeks.some((week) => week.loadKg !== null);

  let summary = "Nothing saved in these weeks.";
  if (latest) {
    summary = `Most in one set: ${latest.bestSet} ${unit} (week of ${shortWeek(latest.weekStart)})`;
    if (first !== latest) summary += `, from ${first.bestSet} in the week of ${shortWeek(first.weekStart)}`;
    summary += `. ${saved.length} of ${trend.weeks.length} weeks with something saved.`;
  }

  return (
    <figure aria-labelledby={titleId} className="grid gap-x-8 gap-y-3 py-5 lg:grid-cols-[18rem_minmax(0,1fr)]">
      {/* Left: what it is and the headline; right: the chart, as wide as the page allows. */}
      <div className="flex flex-col gap-2">
        <h3 id={titleId} className="font-bold">
          {name} <span className="font-normal text-ink-soft">({unit})</span>
        </h3>
        <p className="text-sm text-ink-soft">{summary}</p>
      </div>
      {latest ? <TrendChart trend={trend} unit={unit} name={name} /> : <div aria-hidden="true" />}
      <details className="lg:col-span-2">
        <summary className="cursor-pointer py-1 text-sm font-bold text-mint">Show as table</summary>
        <TrendTable trend={trend} unit={unit} hasLoad={hasLoad} name={name} />
      </details>
    </figure>
  );
}

/** One series (mint) on one axis: bars from the baseline, rounded at the data end, a gap for weeks without data. */
function TrendChart({ trend, unit, name }) {
  const [hover, setHover] = useState(null);
  const weeks = trend.weeks;
  const max = Math.max(1, ...weeks.map((w) => w.bestSet ?? 0));
  const niceMax = max <= 5 ? max : Math.ceil(max / 4) * 4; // whole-number ticks at 0, half and the top
  const W = 760,
    H = 170,
    left = 34,
    right = 8,
    top = 18,
    bottom = 28,
    plotH = H - top - bottom;
  const step = (W - left - right) / weeks.length;
  const bar = Math.max(6, Math.min(36, step - 10));
  const y = (v) => top + plotH - (v / niceMax) * plotH;
  const ticks = niceMax <= 5 ? Array.from({ length: niceMax + 1 }, (_, i) => i) : [0, niceMax / 2, niceMax];
  const lastWithData = weeks.findLastIndex((w) => w.sessions > 0);

  const describe = (w) =>
    w.sessions === 0
      ? `Week of ${shortWeek(w.weekStart)}: nothing saved`
      : `Week of ${shortWeek(w.weekStart)}: most in one set ${w.bestSet} ${unit}; ${w.sessions} session${w.sessions === 1 ? "" : "s"}, ` +
        `${w.sets} set${w.sets === 1 ? "" : "s"}, ${w.total} ${unit} in all${w.loadKg ? `; load up to ${w.loadKg} kg` : ""}`;

  return (
    <div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`${name}: most in one set each week, in ${unit}`}
        className="max-h-56 w-full"
      >
        {ticks.map((v) => (
          <g key={v}>
            <line
              x1={left}
              x2={W - right}
              y1={y(v)}
              y2={y(v)}
              stroke="currentColor"
              strokeOpacity={v === 0 ? 0.5 : 0.12}
            />
            <text x={left - 6} y={y(v) + 4} textAnchor="end" fontSize="11" fill="currentColor" opacity="0.75">
              {v}
            </text>
          </g>
        ))}
        {weeks.map((w, i) => {
          const x = left + i * step + (step - bar) / 2;
          const empty = w.sessions === 0;
          const h = empty ? 0 : y(0) - y(w.bestSet);
          return (
            <g key={w.weekStart} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              {/* A hit target the full height of the plot, bigger than the bar. */}
              <rect x={left + i * step} y={top} width={step} height={plotH} fill="transparent">
                <title>{describe(w)}</title>
              </rect>
              {empty ? (
                <line
                  x1={x}
                  x2={x + bar}
                  y1={y(0) - 1}
                  y2={y(0) - 1}
                  stroke="currentColor"
                  strokeOpacity="0.45"
                  strokeDasharray="2 2"
                  pointerEvents="none"
                />
              ) : (
                <path
                  pointerEvents="none"
                  fill="var(--color-mint)"
                  opacity={hover === null || hover === i ? 1 : 0.55}
                  d={
                    `M${x},${y(0)} V${y(0) - h + Math.min(4, h)} q0,-${Math.min(4, h)} ${Math.min(4, bar / 2)},-${Math.min(4, h)} ` +
                    `H${x + bar - Math.min(4, bar / 2)} q${Math.min(4, bar / 2)},0 ${Math.min(4, bar / 2)},${Math.min(4, h)} V${y(0)} Z`
                  }
                />
              )}
              {i === lastWithData && (
                <text
                  x={x + bar / 2}
                  y={y(w.bestSet) - 5}
                  textAnchor="middle"
                  fontSize="12"
                  fontWeight="700"
                  fill="currentColor"
                  pointerEvents="none"
                >
                  {w.bestSet}
                </text>
              )}
              {(i === 0 || i === weeks.length - 1 || i % 4 === 0) && (
                <text x={x + bar / 2} y={H - 10} textAnchor="middle" fontSize="11" fill="currentColor" opacity="0.75">
                  {shortWeek(w.weekStart)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      {/* Under the chart, so it never covers the bars. The same words as each bar's title and the table. */}
      <p aria-hidden="true" className="min-h-[1.5rem] text-sm text-ink-soft">
        {hover !== null ? describe(weeks[hover]) : "Point at a week to see its numbers."}
      </p>
    </div>
  );
}

function TrendTable({ trend, unit, hasLoad, name }) {
  return (
    <div className="max-h-80 overflow-auto">
      <table className="mt-2 w-full border-collapse text-left">
        <caption className="sr-only">{name}, week by week</caption>
        <thead className="sticky top-0 bg-white">
          <tr className="border-b border-ink/25">
            {[
              "Week of",
              "Sessions",
              "Sets",
              `Total (${unit})`,
              "Per set",
              "Most in one set",
              ...(trend.perSide ? ["Left", "Right"] : []),
              ...(hasLoad ? ["Load (kg)"] : []),
            ].map((label) => (
              <th key={label} scope="col" className="whitespace-nowrap px-3 py-2 text-sm font-bold text-ink-soft">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[...trend.weeks].reverse().map((w) => (
            <tr key={w.weekStart} className="border-b border-ink/15">
              <th scope="row" className="px-2 py-1.5 font-normal">
                {shortWeek(w.weekStart)}
              </th>
              {w.sessions === 0 ? (
                <td colSpan={5 + (trend.perSide ? 2 : 0) + (hasLoad ? 1 : 0)} className="px-2 py-1.5 text-ink-soft">
                  Nothing saved
                </td>
              ) : (
                <>
                  <td className="tabular px-2 py-1.5">{w.sessions}</td>
                  <td className="tabular px-2 py-1.5">{w.sets}</td>
                  <td className="tabular px-2 py-1.5">{w.total}</td>
                  <td className="tabular px-2 py-1.5">{format(w.perSet)}</td>
                  <td className="tabular px-2 py-1.5">{format(w.bestSet)}</td>
                  {trend.perSide && <td className="tabular px-2 py-1.5">{format(w.sides?.left)}</td>}
                  {trend.perSide && <td className="tabular px-2 py-1.5">{format(w.sides?.right)}</td>}
                  {hasLoad && <td className="tabular px-2 py-1.5">{format(w.loadKg)}</td>}
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
