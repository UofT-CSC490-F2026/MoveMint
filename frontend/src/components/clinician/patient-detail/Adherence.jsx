import { formatDay } from "@/lib/format.js";
import { Th } from "@/components/ui/Table.jsx";
import { HEAD_ROW } from "@/components/clinician/patient-detail/shared.jsx";

/** Planned (outline) vs done (solid) per day, unwell days marked. Bars, not colour alone: heights carry it. */
export function AdherenceChart({ days }) {
  const max = Math.max(1, ...days.map((d) => Math.max(d.planned, d.done)));
  const W = 760,
    H = 200,
    left = 36,
    bottom = 36,
    top = 16,
    plotH = H - top - bottom;
  const step = (W - left - 8) / days.length;
  const bar = Math.max(6, step - 6);
  const y = (v) => top + plotH - (v / max) * plotH;
  const ticks = Array.from({ length: max + 1 }, (_, i) => i).filter((v) => max <= 6 || v % 2 === 0);
  return (
    <figure>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby="chart-title" className="w-full">
        <title id="chart-title">Exercises planned and done each day for the last {days.length} days</title>
        {ticks.map((v) => (
          <g key={v}>
            <line x1={left} x2={W - 8} y1={y(v)} y2={y(v)} stroke="currentColor" strokeOpacity="0.12" />
            <text x={left - 8} y={y(v) + 4} textAnchor="end" fontSize="12" fill="currentColor" opacity="0.75">
              {v}
            </text>
          </g>
        ))}
        {days.map((d, i) => {
          const x = left + i * step + (step - bar) / 2;
          return (
            <g key={d.date}>
              {d.planned > 0 && (
                <rect
                  x={x}
                  y={y(d.planned)}
                  width={bar}
                  height={y(0) - y(d.planned)}
                  fill="none"
                  stroke="var(--color-ink-soft)"
                  strokeWidth="1.5"
                  rx="2"
                />
              )}
              {d.done > 0 && (
                <rect
                  x={x + 3}
                  y={y(d.done)}
                  width={bar - 6}
                  height={y(0) - y(d.done)}
                  fill="var(--color-mint)"
                  rx="1.5"
                />
              )}
              {d.unwell > 0 && (
                <text
                  x={x + bar / 2}
                  y={y(Math.max(d.planned, d.done)) - 4}
                  textAnchor="middle"
                  fontSize="13"
                  fontWeight="700"
                  fill="var(--color-vermilion)"
                >
                  !
                </text>
              )}
              {i % 7 === 0 && (
                <text x={x} y={H - 14} fontSize="12" fill="currentColor" opacity="0.75">
                  {formatDay(d.date, { month: "short", day: "numeric" })}
                </text>
              )}
            </g>
          );
        })}
        <line x1={left} x2={W - 8} y1={y(0)} y2={y(0)} stroke="currentColor" strokeOpacity="0.5" />
      </svg>
      <figcaption className="mt-1 flex flex-wrap gap-x-6 gap-y-1 text-sm text-ink-soft">
        <span>
          <span aria-hidden="true" className="mr-1 inline-block size-3 border-2 border-ink-soft align-middle" /> Planned
        </span>
        <span>
          <span aria-hidden="true" className="mr-1 inline-block size-3 bg-mint align-middle" /> Done
        </span>
        <span>
          <span aria-hidden="true" className="mr-1 font-bold text-vermilion">
            !
          </span>{" "}
          Felt unwell that day
        </span>
        <span>No outline: nothing planned</span>
      </figcaption>
    </figure>
  );
}

export function DayTable({ days }) {
  return (
    <div className="max-h-96 overflow-y-auto">
      <table className="mt-2 w-full max-w-xl border-collapse text-left">
        <thead className="sticky top-0 bg-white">
          <tr className={HEAD_ROW}>
            {["Day", "Planned", "Done", "Extra", "Felt unwell"].map((label) => (
              <Th key={label} scope="col">
                {label}
              </Th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[...days].reverse().map((d) => (
            <tr key={d.date} className="border-b border-ink/15">
              <th scope="row" className="px-3 py-1.5 font-normal">
                {formatDay(d.date, { weekday: "short", month: "short", day: "numeric" })}
              </th>
              <td className="tabular px-3 py-1.5">{d.planned}</td>
              <td className="tabular px-3 py-1.5">{d.done}</td>
              <td className="tabular px-3 py-1.5">{d.extra}</td>
              <td className="tabular px-3 py-1.5">{d.unwell}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
