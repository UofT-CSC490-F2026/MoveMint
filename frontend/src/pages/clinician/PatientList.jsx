import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext.jsx";
import { expireReferralCode, listPatients, listReferralCodes, resendInvite } from "../../api/index.js";
import BulkReminder from "../../components/clinician/BulkReminder.jsx";
import { Flags, LoadState, SmallButton, When, formatDate, formatDateTime, percent } from "../../components/clinician/common.jsx";
import { AlertIcon } from "../../components/Icons.jsx";
import { InviteForm, codeStatus, sentMessage } from "../../components/clinician/Invites.jsx";

const COLUMNS = [
  { key: "attention", label: "How they’re doing" },
  { key: "name", label: "Patient" },
  { key: "last", label: "Last exercise" },
  { key: "adherence", label: "This week" },
];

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
const FLAG_FILTERS = [
  { key: "all", label: "Any situation (everyone)", test: () => true },
  { key: "attention", label: "Need any follow-up", test: needsAttention },
  ...Object.entries(WHO).map(([key, label]) => ({ key, label, test: (p) => p.reasons.includes(key) })),
  { key: "none", label: "Are on track (nothing to follow up)", test: (p) => !p.reasons.length },
];

const STATUS_FILTERS = [
  { key: "all", label: "All patients" },
  { key: "active", label: "Active: doing a plan" },
  { key: "paused", label: "Paused" },
  { key: "discharged", label: "Discharged" },
];
const statusOf = (p) => p.status ?? "active";

/** "Whose patients": everyone the clinician can see, the ones on their care team, or the ones they're main clinician for.
 * Heads also see clinic patients they aren't on the team for (myAccess "head"), so only they get the middle option. */
const ownerFilters = (isHead) => [
  { key: "all", label: isHead ? "Everyone in the clinic" : "All my patients", test: () => true },
  ...(isHead ? [{ key: "team", label: "On my care team", test: (p) => p.myAccess !== "head" }] : []),
  { key: "main", label: "I’m their main clinician", test: (p, me) => p.mainClinicianId === me },
];

/** The at-a-glance line above the table. Each part filters the table; only parts with someone in them show. */
const SUMMARY = [
  { key: "attention", words: (n) => `${n} to follow up with` },
  { key: "unwell", words: (n) => `${n} felt unwell`, urgent: true },
  { key: "needs_baseline", words: (n) => `${n} waiting for a first session` },
  { key: "no_activity", words: (n) => `${n} with no activity this week`, urgent: true },
  { key: "low_adherence", words: (n) => `${n} with low adherence` },
];

/** Landing page for clinicians: their patients, the ones needing attention first. */
export default function PatientList() {
  const navigate = useNavigate();
  const auth = useAuth();
  const me = auth.user.id;
  const OWNER_FILTERS = useMemo(() => ownerFilters(auth.user.clinic?.myRole === "head"), [auth.user.clinic?.myRole]);
  const [owner, setOwner] = useState("all");
  const [state, setState] = useState({ status: "loading", data: null });
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState("attention");
  const [flag, setFlag] = useState("all");
  const [status, setStatus] = useState("all");
  const [selected, setSelected] = useState([]); // patient ids, for bulk reminders
  const [inviting, setInviting] = useState(false);
  const [invites, setInvites] = useState(null); // active invites: people asked to join who haven't yet
  const notice = useLocation().state?.notice;

  const loadInvites = useCallback(() => {
    listReferralCodes()
      .then((codes) => setInvites(codes.filter((c) => c.invite && c.status === "active")))
      .catch(() => {}); // the patient list matters more; the section just doesn't show
  }, []);
  const load = useCallback(() => {
    setState((s) => ({ status: s.data ? "refreshing" : "loading", data: s.data }));
    listPatients()
      .then((data) => setState({ status: "ready", data }))
      .catch(() => setState((s) => ({ status: s.data ? "ready" : "error", data: s.data, refreshFailed: Boolean(s.data) })));
    loadInvites(); // someone who joined since leaves "Waiting to join" and appears in the table
  }, [loadInvites]);
  useEffect(load, [load]);

  const rows = useMemo(() => {
    const patients = state.data?.patients ?? [];
    const flagTest = FLAG_FILTERS.find((f) => f.key === flag).test;
    const ownerTest = (OWNER_FILTERS.find((f) => f.key === owner) ?? OWNER_FILTERS[0]).test;
    const found = patients.filter(
      (p) =>
        p.firstName.toLowerCase().includes(query.trim().toLowerCase()) &&
        flagTest(p) &&
        ownerTest(p, me) &&
        (status === "all" || statusOf(p) === status),
    );
    const sorted = [...found];
    if (sort === "name") sorted.sort((a, b) => a.firstName.localeCompare(b.firstName));
    if (sort === "last") sorted.sort((a, b) => (a.lastActivityAt ?? "") .localeCompare(b.lastActivityAt ?? ""));
    if (sort === "adherence") sorted.sort((a, b) => (a.last7Days.adherence ?? 2) - (b.last7Days.adherence ?? 2));
    return sorted; // "attention" keeps the server's order
  }, [state.data, query, sort, flag, status, owner, OWNER_FILTERS, me]);
  const filtered = Boolean(query.trim()) || flag !== "all" || status !== "all" || owner !== "all";
  const clearFilters = () => {
    setQuery("");
    setOwner("all");
    setFlag("all");
    setStatus("all");
  };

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
          <h1 className="text-[2rem] font-bold tracking-[-0.01em]">Your Patients</h1>
          {state.data && (
            <p className="mt-1 text-ink-soft">
              Updated {formatDateTime(state.data.asOf)} · Figures cover the last {state.data.windowDays} days
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-3">
          <SmallButton variant="primary" onClick={() => setInviting(true)} aria-expanded={inviting}>
            Invite a patient
          </SmallButton>
          {state.data && (
            <SmallButton onClick={load} disabled={state.status === "refreshing"}>
              {state.status === "refreshing" ? "Refreshing…" : "Refresh"}
            </SmallButton>
          )}
        </div>
      </header>

      <InviteSection
        inviting={inviting}
        invites={invites}
        onClose={() => setInviting(false)}
        onChange={(update) => setInvites((list) => update(list ?? []))}
      />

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
          {state.data.patients.length > 0 && (
            <Summary patients={state.data.patients} flag={flag} onPick={(key) => setFlag((f) => (f === key ? "all" : key))} />
          )}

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
            <FilterSelect label="Whose patients" value={owner} onChange={setOwner} options={OWNER_FILTERS} />
            <FilterSelect label="Show patients who" value={flag} onChange={setFlag} options={FLAG_FILTERS} />
            <FilterSelect label="Care status" value={status} onChange={setStatus} options={STATUS_FILTERS} />
            {filtered && (
              <SmallButton onClick={clearFilters}>Clear filters</SmallButton>
            )}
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
                Patients appear here after they sign up with one of your codes, or when a head of your clinic adds you to
                their care team. Use “Invite a patient” to email them a code, or{" "}
                <Link to="/clinician/codes" className="font-bold text-mint">
                  create a code to print
                </Link>
                .
              </p>
              <NoPatientsYet />
            </div>
          ) : rows.length === 0 ? (
            <div className="rounded-control border-2 border-ink/20 p-6">
              <p className="font-bold">No patients match these filters.</p>
              <button type="button" onClick={clearFilters} className="mt-1 min-h-11 font-bold text-mint underline underline-offset-4">
                Clear filters
              </button>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[48rem] border-collapse text-left">
                <caption className="sr-only">Your patients. Sorted by {COLUMNS.find((c) => c.key === sort).label.toLowerCase()}.</caption>
                <thead>
                  <tr className="border-b-2 border-ink">
                    <th scope="col" className="w-12 px-3 py-2">
                      <SelectBox
                        label={filtered ? "Select all patients shown" : "Select all patients"}
                        checked={allShown}
                        mixed={someShown && !allShown}
                        onChange={toggleShown}
                      />
                    </th>
                    <SortHeader column="name" sort={sort} setSort={setSort}>Patient</SortHeader>
                    <th scope="col" className="px-3 py-2 font-bold">Age</th>
                    <SortHeader column="attention" sort={sort} setSort={setSort}>How they’re doing</SortHeader>
                    <SortHeader column="last" sort={sort} setSort={setSort}>Last exercise</SortHeader>
                    <SortHeader column="adherence" sort={sort} setSort={setSort}>This week</SortHeader>
                    <th scope="col" className="px-3 py-2 font-bold">Unwell reports</th>
                    <th scope="col" className="px-3 py-2 font-bold">Joined</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => (
                    <tr
                      key={p.id}
                      // The whole row opens the patient (the name is the real link, for keyboards and screen readers).
                      onClick={(event) => {
                        if (!event.target.closest("a, button, input, label")) navigate(`/clinician/patients/${p.id}`);
                      }}
                      className={`cursor-pointer border-b border-ink/15 align-middle hover:bg-ground-deep ${chosen.includes(p.id) ? "bg-mint-pale" : ""}`}
                    >
                      <td className="px-3 py-3">
                        <SelectBox label={`Select ${p.firstName}`} checked={chosen.includes(p.id)} onChange={() => toggle(p.id)} />
                      </td>
                      <th scope="row" className="px-3 py-3">
                        <Link to={`/clinician/patients/${p.id}`} className="whitespace-nowrap text-lg font-bold text-mint">
                          {p.firstName}
                        </Link>
                        {p.myAccess && p.myAccess !== "full" && (
                          <span className="mt-1 block w-fit text-sm text-ink-soft">
                            {p.myAccess === "view" ? "View only" : "Not on care team"}
                          </span>
                        )}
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
                          <span title={`About ${p.age}: born in ${p.birthYear}`}>
                            {p.age}
                            <span className="sr-only"> (about {p.age}, born {p.birthYear})</span>
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-3">
                        <Flags reasons={p.reasons} unacknowledged={p.unacknowledgedUnwell} none="On track" />
                      </td>
                      <td className="px-3 py-3">
                        <When iso={p.lastActivityAt} />
                      </td>
                      <td className="tabular whitespace-nowrap px-3 py-3">
                        {p.last7Days.planned ? `${p.last7Days.done} of ${p.last7Days.planned}` : "Nothing planned"}
                        {p.last7Days.planned > 0 && <span className="block text-ink-soft">{percent(p.last7Days.adherence)}</span>}
                        <Trend trend={p.trend} before={p.previous7Days?.adherence} />
                      </td>
                      <td className="tabular px-3 py-3">
                        {p.last7Days.unwellReports}
                        {p.lastUnwellAt && (
                          <span className="block text-ink-soft">
                            latest: <When iso={p.lastUnwellAt} withTime lower />
                          </span>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-3">{formatDate(p.joinedAt)}</td>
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

/**
 * "3 need attention · 1 felt unwell · ..." Each part is a toggle button that filters the table to those
 * patients (pressing the active one again shows everyone).
 */
function Summary({ patients, flag, onPick }) {
  const parts = SUMMARY.map((s) => ({
    ...s,
    count: patients.filter(FLAG_FILTERS.find((f) => f.key === s.key).test).length,
  })).filter((s) => s.count > 0);

  if (!parts.some((s) => s.key === "attention")) {
    return <p className="rounded-control border-2 border-mint bg-mint-pale p-3 font-bold">Everyone is on track. No one to follow up with right now.</p>;
  }
  return (
    <section aria-label="Summary" className="rounded-control border-2 border-ink/20 p-3">
      <ul className="flex flex-wrap items-center gap-x-1 gap-y-2">
        {parts.map((s, i) => (
          <li key={s.key} className="flex items-center gap-1">
            {i > 0 && <span aria-hidden="true" className="px-1 text-ink-soft">·</span>}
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

function FilterSelect({ label, value, onChange, options }) {
  return (
    <label className="flex flex-col gap-1 font-bold">
      {label}
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="min-h-11 rounded-control border-2 border-ink bg-ground px-3 font-normal"
      >
        {options.map((o) => (
          <option key={o.key} value={o.key}>{o.label}</option>
        ))}
      </select>
    </label>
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

/**
 * The invite form, and everyone invited who hasn't joined yet, so at the first visit the clinician can
 * see the email went out (and resend or cancel it) before the patient leaves. Once they join, they move
 * to the table. Run-out and cancelled invites live on Referral codes, which can send them again.
 */
function InviteSection({ inviting, invites, onClose, onChange }) {
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(null);

  function sent(code) {
    onChange((list) => [code, ...list]);
    onClose();
    setMessage(`${sentMessage(code)} ${code.invite.first_name} will appear in your patients once they join.`);
  }

  async function act(c, action) {
    setBusy(true);
    try {
      if (action === "resend") {
        const updated = await resendInvite(c.code);
        onChange((list) => list.map((x) => (x.code === c.code ? updated : x)));
        setMessage(sentMessage(updated, true));
      } else {
        await expireReferralCode(c.code);
        onChange((list) => list.filter((x) => x.code !== c.code));
        setMessage(`The invitation to ${c.invite.first_name} is cancelled.`);
      }
    } catch (error) {
      setMessage(error.message || "Something went wrong. Try again.");
    } finally {
      setBusy(false);
      setConfirming(null);
    }
  }

  return (
    <>
      {inviting && <InviteForm startName="" days={14} onSent={sent} onCancel={onClose} />}
      <p aria-live="polite" className="font-bold empty:hidden">{message}</p>
      {invites?.length > 0 && (
        <section aria-labelledby="waiting-heading" className="flex flex-col gap-2">
          <h2 id="waiting-heading" className="text-xl font-bold">Waiting to join ({invites.length})</h2>
          <ul className="flex flex-col divide-y divide-ink/15 border-y border-ink/15">
            {invites.map((c) => (
              <li key={c.code} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div>
                  <p className="font-bold">{c.invite.first_name}</p>
                  <p className="break-all text-ink-soft">
                    {c.invite.email} · {codeStatus(c)}
                    {c.invite.sent_at ? ` ${formatDate(c.invite.sent_at)}` : ""} · works until {formatDate(c.expires_at)}
                  </p>
                </div>
                {confirming === c.code ? (
                  <span role="group" aria-label={`Cancel the invitation to ${c.invite.first_name}?`} className="flex flex-wrap items-center gap-2">
                    <span className="font-bold">Cancel this invitation?</span>
                    <SmallButton onClick={() => act(c, "cancel")} disabled={busy}>Yes, cancel</SmallButton>
                    <SmallButton onClick={() => setConfirming(null)}>Keep it</SmallButton>
                  </span>
                ) : (
                  <span className="flex flex-wrap gap-2">
                    <SmallButton onClick={() => act(c, "resend")} disabled={busy}
                      aria-label={`Resend the invitation to ${c.invite.first_name}`}>Resend</SmallButton>
                    <SmallButton onClick={() => setConfirming(c.code)}
                      aria-label={`Cancel the invitation to ${c.invite.first_name}`}>Cancel</SmallButton>
                  </span>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

/** For a clinician who isn't a head: who to ask for patients. */
function NoPatientsYet() {
  const auth = useAuth();
  if (auth.user.clinic?.myRole === "head") return null;
  return (
    <p className="mt-1 text-ink-soft">
      New to {auth.user.clinic?.name ?? "the clinic"}? Ask a head of the clinic to add you to a patient’s care team.
    </p>
  );
}
