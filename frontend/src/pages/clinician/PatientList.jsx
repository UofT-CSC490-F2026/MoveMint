import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { listPatients } from "../../api/index.js";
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

  return (
    <div className="flex flex-col gap-6 text-base">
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
              <table className="w-full min-w-[44rem] border-collapse text-left">
                <caption className="sr-only">Your patients. Sorted by {COLUMNS.find((c) => c.key === sort).label.toLowerCase()}.</caption>
                <thead>
                  <tr className="border-b-2 border-ink">
                    <SortHeader column="name" sort={sort} setSort={setSort}>Patient</SortHeader>
                    <SortHeader column="attention" sort={sort} setSort={setSort}>Needs attention</SortHeader>
                    <SortHeader column="last" sort={sort} setSort={setSort}>Last exercise</SortHeader>
                    <SortHeader column="adherence" sort={sort} setSort={setSort}>This week</SortHeader>
                    <th scope="col" className="px-3 py-2 font-bold">Unwell reports</th>
                    <th scope="col" className="px-3 py-2 font-bold">Joined</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.id} className="border-b border-ink/15 align-top">
                      <th scope="row" className="px-3 py-3">
                        <Link to={`/clinician/patients/${p.id}`} className="text-lg font-bold text-mint">
                          {p.firstName}
                        </Link>
                      </th>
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
