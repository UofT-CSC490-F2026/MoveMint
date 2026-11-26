import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { listPatients } from "../../api/index.js";
import BulkReminder from "../../components/clinician/BulkReminder.jsx";
import { Flags, LoadState, SmallButton, ago, formatDate, formatDateTime, percent } from "../../components/clinician/common.jsx";

const COLUMNS = [
  { key: "attention", label: "Needs attention" },
  { key: "name", label: "Patient" },
  { key: "last", label: "Last exercise" },
  { key: "adherence", label: "This week" },
];

/** Landing page for clinicians: their patients, the ones needing attention first. */
export default function PatientList() {
  const [state, setState] = useState({ status: "loading", data: null });
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState("attention");
  const [selected, setSelected] = useState([]); // patient ids, for bulk reminders
  const notice = useLocation().state?.notice;

  const load = useCallback(() => {
    setState((s) => ({ status: s.data ? "refreshing" : "loading", data: s.data }));
    listPatients()
      .then((data) => setState({ status: "ready", data }))
      .catch(() => setState((s) => ({ status: s.data ? "ready" : "error", data: s.data, refreshFailed: Boolean(s.data) })));
  }, []);
  useEffect(load, [load]);

  const rows = useMemo(() => {
    const patients = state.data?.patients ?? [];
    const found = patients.filter((p) => p.firstName.toLowerCase().includes(query.trim().toLowerCase()));
    const sorted = [...found];
    if (sort === "name") sorted.sort((a, b) => a.firstName.localeCompare(b.firstName));
    if (sort === "last") sorted.sort((a, b) => (a.lastActivityAt ?? "") .localeCompare(b.lastActivityAt ?? ""));
    if (sort === "adherence") sorted.sort((a, b) => (a.last7Days.adherence ?? 2) - (b.last7Days.adherence ?? 2));
    return sorted; // "attention" keeps the server's order
  }, [state.data, query, sort]);

  // Only patients still on the list stay selected (after a refresh, a transfer elsewhere...).
  const known = useMemo(() => new Set((state.data?.patients ?? []).map((p) => p.id)), [state.data]);
  const chosen = selected.filter((id) => known.has(id));
  const toggle = (id) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const shownIds = rows.map((p) => p.id);
  const allShown = shownIds.length > 0 && shownIds.every((id) => chosen.includes(id));
  const someShown = shownIds.some((id) => chosen.includes(id));
  const toggleShown = () => setSelected((s) => (allShown ? s.filter((id) => !shownIds.includes(id)) : [...new Set([...s, ...shownIds])]));

  return (
    <div className="flex flex-col gap-6 text-base">
      {notice && (
        <p role="status" className="rounded-control border-2 border-mint bg-mint-pale p-3 font-bold">
          {notice}
        </p>
      )}
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[2rem] font-bold tracking-[-0.01em]">Patients</h1>
          {state.data && (
            <p className="mt-1 text-ink-soft">
              Updated {formatDateTime(state.data.asOf)} · figures cover the last {state.data.windowDays} days
            </p>
          )}
        </div>
        {state.data && (
          <SmallButton onClick={load} disabled={state.status === "refreshing"}>
            {state.status === "refreshing" ? "Refreshing…" : "Refresh"}
          </SmallButton>
        )}
      </header>

      {state.refreshFailed && (
        <p role="alert" className="font-bold">
          Couldn’t refresh. Showing data from {formatDateTime(state.data.asOf)}.
        </p>
      )}
      {(state.status === "loading" || state.status === "error") && (
        <LoadState status={state.status} what="your patients" onRetry={load} />
      )}

      {state.data && (
        <>
          <div className="flex flex-wrap items-end gap-4">
            <label className="flex flex-col gap-1 font-bold">
              Find a patient
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                className="min-h-11 w-72 max-w-full rounded-control border-2 border-ink bg-ground px-3 font-normal"
              />
            </label>
            <p className="pb-2 text-ink-soft" aria-live="polite">
              {rows.length} of {state.data.patients.length} {state.data.patients.length === 1 ? "patient" : "patients"}
            </p>
          </div>

          {state.data.patients.length > 0 && (
            <BulkReminder selected={chosen} onClear={(keep = []) => setSelected(keep)} />
          )}

          {state.data.patients.length === 0 ? (
            <div className="rounded-control border-2 border-ink/20 p-6">
              <p className="font-bold">No patients yet.</p>
              <p className="mt-1 text-ink-soft">
                Patients appear here after they sign up with one of your codes.{" "}
                <Link to="/clinician/codes" className="font-bold text-mint">
                  Create a referral code
                </Link>
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[48rem] border-collapse text-left">
                <caption className="sr-only">Your patients. Sorted by {COLUMNS.find((c) => c.key === sort).label.toLowerCase()}.</caption>
                <thead>
                  <tr className="border-b-2 border-ink">
                    <th scope="col" className="w-12 px-3 py-2">
                      <SelectBox
                        label={query.trim() ? "Select all patients shown" : "Select all patients"}
                        checked={allShown}
                        mixed={someShown && !allShown}
                        onChange={toggleShown}
                      />
                    </th>
                    <SortHeader column="name" sort={sort} setSort={setSort}>Patient</SortHeader>
                    <th scope="col" className="px-3 py-2 font-bold">Age</th>
                    <SortHeader column="attention" sort={sort} setSort={setSort}>Needs attention</SortHeader>
                    <SortHeader column="last" sort={sort} setSort={setSort}>Last exercise</SortHeader>
                    <SortHeader column="adherence" sort={sort} setSort={setSort}>This week</SortHeader>
                    <th scope="col" className="px-3 py-2 font-bold">Unwell reports</th>
                    <th scope="col" className="px-3 py-2 font-bold">Joined</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.id} className={`border-b border-ink/15 align-top ${chosen.includes(p.id) ? "bg-mint-pale" : ""}`}>
                      <td className="px-3 py-3">
                        <SelectBox label={`Select ${p.firstName}`} checked={chosen.includes(p.id)} onChange={() => toggle(p.id)} />
                      </td>
                      <th scope="row" className="px-3 py-3">
                        <Link to={`/clinician/patients/${p.id}`} className="text-lg font-bold text-mint">
                          {p.firstName}
                        </Link>
                        {p.status && p.status !== "active" && (
                          <span className="mt-1 block w-fit rounded-marker border-2 border-ink px-2 text-sm font-bold">
                            {p.status === "paused" ? "Paused" : "Discharged"}
                          </span>
                        )}
                      </th>
                      <td className="tabular px-3 py-3">
                        {p.age === null || p.age === undefined ? (
                          <span className="text-ink-soft">Not given</span>
                        ) : (
                          <>
                            about {p.age}
                            <span className="sr-only"> (born {p.birthYear})</span>
                          </>
                        )}
                      </td>
                      <td className="px-3 py-3">
                        <Flags reasons={p.reasons} unacknowledged={p.unacknowledgedUnwell} />
                      </td>
                      <td className="px-3 py-3">
                        {ago(p.lastActivityAt)}
                        {p.lastActivityAt && <span className="block text-ink-soft">{formatDate(p.lastActivityAt)}</span>}
                      </td>
                      <td className="tabular px-3 py-3">
                        {p.last7Days.planned ? `${p.last7Days.done} of ${p.last7Days.planned}` : "Nothing planned"}
                        {p.last7Days.planned > 0 && <span className="block text-ink-soft">{percent(p.last7Days.adherence)}</span>}
                        <Trend trend={p.trend} before={p.previous7Days?.adherence} />
                      </td>
                      <td className="tabular px-3 py-3">
                        {p.last7Days.unwellReports}
                        {p.lastUnwellAt && <span className="block text-ink-soft">last {formatDateTime(p.lastUnwellAt)}</span>}
                      </td>
                      <td className="px-3 py-3">{formatDate(p.joinedAt)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}

/** A 44px-tall checkbox target; mixed shows the "some selected" state on the select-all box. */
function SelectBox({ label, checked, mixed = false, onChange }) {
  const box = useRef(null);
  useEffect(() => {
    if (box.current) box.current.indeterminate = mixed;
  }, [mixed]);
  return (
    <label className="flex min-h-11 min-w-11 cursor-pointer items-center justify-center">
      <input ref={box} type="checkbox" checked={checked} onChange={onChange} aria-label={label}
        className="size-5 cursor-pointer accent-[var(--color-mint)]" />
    </label>
  );
}

function SortHeader({ column, sort, setSort, children }) {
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
function Trend({ trend, before }) {
  const shown = TREND[trend];
  if (!shown) return null;
  return (
    <span className="mt-1 flex items-center gap-1 font-bold">
      <svg aria-hidden="true" viewBox="0 0 20 20" className="size-5 shrink-0" fill="none" stroke="currentColor" strokeWidth="3"
        strokeLinecap="round" strokeLinejoin="round">
        <path d={shown.arrow} />
      </svg>
      {shown.words(before)}
    </span>
  );
}
