// The patient list's summary counts, filters, sortable headers, selection boxes and trend marks.
import { useEffect, useRef } from "react";
import { percent } from "@/lib/format.js";
import { AlertIcon } from "@/components/ui/Icons.jsx";

// "New" is information, not a problem, so on its own it doesn't count as needing attention.
const needsAttention = (p) => p.reasons.some((r) => r !== "new");

/** Each follow-up reason as the end of "Show patients who…", most urgent first (same keys as REASONS in common.jsx). */
const WHO = {
  unwell: "Reported feeling unwell",
  needs_baseline: "Need their first session in clinic",
  no_activity: "Haven’t exercised in 7 days",
  low_adherence: "Did under half their exercises",
  no_plan: "Have nothing planned today",
  new: "Joined in the last 30 days",
};

/** What the "Show patients who" filter can show: everyone, anyone needing attention, or one attention reason. */
export const FLAG_FILTERS = [
  { key: "all", label: "Any situation (everyone)", test: () => true },
  { key: "attention", label: "Need any follow-up", test: needsAttention },
  ...Object.entries(WHO).map(([key, label]) => ({ key, label, test: (p) => p.reasons.includes(key) })),
  { key: "none", label: "Are on track (nothing to follow up)", test: (p) => !p.reasons.length },
];

/** The at-a-glance line above the table. Each part filters the table; only parts with someone in them show. */
const SUMMARY = [
  { key: "attention", words: (n) => `${n} to follow up with` },
  { key: "unwell", words: (n) => `${n} felt unwell`, urgent: true },
  { key: "needs_baseline", words: (n) => `${n} waiting for a first session` },
  { key: "no_activity", words: (n) => `${n} with no activity this week`, urgent: true },
  { key: "low_adherence", words: (n) => `${n} with low adherence` },
];

/**
 * "3 need attention · 1 felt unwell · ..." Each part is a toggle button that filters the table to those
 * patients (pressing the active one again shows everyone).
 */
export function Summary({ patients, flag, onPick }) {
  const parts = SUMMARY.map((s) => ({
    ...s,
    count: patients.filter(FLAG_FILTERS.find((f) => f.key === s.key).test).length,
  })).filter((s) => s.count > 0);

  if (!parts.some((s) => s.key === "attention")) {
    return (
      <p className="rounded-control border-2 border-mint bg-mint-pale p-3 font-bold">
        Everyone is on track. No one to follow up with right now.
      </p>
    );
  }
  return (
    <section aria-label="Summary" className="rounded-control border-2 border-ink/20 p-3">
      <ul className="flex flex-wrap items-center gap-x-1 gap-y-2">
        {parts.map((s, i) => (
          <li key={s.key} className="flex items-center gap-1">
            {i > 0 && (
              <span aria-hidden="true" className="px-1 text-ink-soft">
                ·
              </span>
            )}
            <button
              type="button"
              aria-pressed={flag === s.key}
              onClick={() => onPick(s.key)}
              className={[
                "inline-flex min-h-11 items-center gap-1.5 rounded-control px-2 font-bold underline-offset-4",
                flag === s.key ? "bg-ink text-ground" : "hover:underline",
                flag !== s.key && s.urgent ? "text-vermilion" : "",
              ].join(" ")}
            >
              {s.urgent && <AlertIcon className="size-5 shrink-0" />}
              {s.words(s.count)}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function FilterSelect({ label, value, onChange, options }) {
  return (
    <label className="flex flex-col gap-1 font-bold">
      {label}
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="min-h-11 rounded-control border-2 border-ink bg-ground px-3 font-normal"
      >
        {options.map((o) => (
          <option key={o.key} value={o.key}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

/** A 44px-tall checkbox target; mixed shows the "some selected" state on the select-all box. */
export function SelectBox({ label, checked, mixed = false, onChange }) {
  const box = useRef(null);
  useEffect(() => {
    if (box.current) box.current.indeterminate = mixed;
  }, [mixed]);
  return (
    <label className="flex min-h-11 min-w-11 cursor-pointer items-center justify-center">
      <input
        ref={box}
        type="checkbox"
        checked={checked}
        onChange={onChange}
        aria-label={label}
        className="size-5 cursor-pointer accent-[var(--color-mint)]"
      />
    </label>
  );
}

export function SortHeader({ column, sort, setSort, children }) {
  const active = sort === column;
  return (
    <th scope="col" aria-sort={active ? (column === "name" ? "ascending" : "other") : undefined} className="px-3 py-2">
      <button
        type="button"
        onClick={() => setSort(column)}
        className={`min-h-11 font-bold underline-offset-4 ${active ? "underline decoration-2" : "text-ink-soft hover:text-ink"}`}
      >
        {children}
        {active && <span className="sr-only"> (sorted)</span>}
      </button>
    </th>
  );
}

const TREND = {
  up: { arrow: "M4 14 L10 6 L16 14", words: (before) => `Up from ${percent(before)}` },
  down: { arrow: "M4 6 L10 14 L16 6", words: (before) => `Down from ${percent(before)}` },
  steady: { arrow: "M3 10 H17", words: () => "Same as last week" },
};

/** Week-over-week change: an arrow plus words (never the arrow or colour alone). Nothing without two weeks. */
export function Trend({ trend, before }) {
  const shown = TREND[trend];
  if (!shown) return null;
  return (
    <span className="mt-1 flex items-center gap-1 font-bold">
      <svg
        aria-hidden="true"
        viewBox="0 0 20 20"
        className="size-5 shrink-0"
        fill="none"
        stroke="currentColor"
        strokeWidth="3"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d={shown.arrow} />
      </svg>
      {shown.words(before)}
    </span>
  );
}
