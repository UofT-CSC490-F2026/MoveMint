import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { acknowledgeUnwellReport, getPatientDetail } from "../../api/index.js";
import { describeTarget, getExercise } from "../../data/exercises.js";
import { Flags, LoadState, SmallButton, ago, formatDate, formatDateTime, formatDay, percent } from "../../components/clinician/common.jsx";

const DAYS = 28;
const exerciseName = (id) => getExercise(id)?.name ?? id;
const FEELINGS = { easy: "Easy", just_right: "Just right", hard: "Hard" };

export default function PatientDetail() {
  const { patientId } = useParams();
  const location = useLocation();
  const [state, setState] = useState({ status: "loading", data: null });
  const load = useCallback(() => {
    setState({ status: "loading", data: null });
    getPatientDetail(patientId, DAYS)
      .then((data) => setState({ status: "ready", data }))
      .catch((error) => setState({ status: error.status === 404 ? "missing" : "error", data: null }));
  }, [patientId]);
  useEffect(load, [load]);

  if (state.status === "missing") {
    return (
      <div className="text-base">
        <h1 className="text-[2rem] font-bold">Patient not found</h1>
        <p className="mt-2 text-ink-soft">This patient isn’t on your list.</p>
        <Link to="/clinician/patients" className="mt-4 inline-block font-bold text-mint">
          All patients
        </Link>
      </div>
    );
  }
  if (state.status !== "ready") return <LoadState status={state.status} what="this patient" onRetry={load} />;

  const { patient, reasons, unacknowledgedUnwell, emergencyContact, plan, progress, recentResults, unwellReports } = state.data;

  // An acknowledgement updates this page in place (and the flag clears once none are left).
  const acknowledged = ({ report, unacknowledgedUnwell: left }) =>
    setState((s) => ({
      ...s,
      data: {
        ...s.data,
        unwellReports: s.data.unwellReports.map((r) => (r.id === report.id ? report : r)),
        unacknowledgedUnwell: left,
        reasons: left ? s.data.reasons : s.data.reasons.filter((r) => r !== "unwell"),
      },
    }));
  return (
    <div className="flex flex-col gap-8 text-base">
      <div>
        <Link to="/clinician/patients" className="font-bold text-mint">
          ← All patients
        </Link>
        <header className="mt-3 flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-[2rem] font-bold tracking-[-0.01em]">{patient.firstName}</h1>
            <p className="mt-1 text-ink-soft">
              Joined {formatDate(patient.joinedAt)} · last exercise {ago(progress.lastActivityAt).toLowerCase()}
              {progress.lastActivityAt && ` (${formatDateTime(progress.lastActivityAt)})`} · their time zone{" "}
              {patient.timezone}
            </p>
          </div>
          <Flags reasons={reasons} unacknowledged={unacknowledgedUnwell} />
        </header>
        {location.state?.notice && (
          <p role="status" className="mt-4 rounded-control border-2 border-mint bg-mint-pale p-3 font-bold">
            {location.state.notice}
          </p>
        )}
      </div>

      {unwellReports.length > 0 && (
        <UnwellReports patientId={patient.id} reports={unwellReports} onAcknowledged={acknowledged} />
      )}

      <section aria-labelledby="plan-heading" className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="plan-heading" className="text-xl font-bold">
            Plan for today ({formatDay(plan.today)})
          </h2>
          <Link
            to={`/clinician/patients/${patient.id}/plan`}
            className="inline-flex min-h-11 items-center rounded-control bg-mint px-4 font-bold text-ground no-underline hover:bg-mint-deep"
          >
            Change plan
          </Link>
        </div>
        <PlanTable items={plan.current} empty="Nothing planned today." />
        {plan.upcoming.length > 0 && (
          <>
            <h3 className="mt-2 font-bold">Starting later</h3>
            <PlanTable items={plan.upcoming} showStart />
          </>
        )}
      </section>

      <section aria-labelledby="trend-heading" className="flex flex-col gap-3">
        <h2 id="trend-heading" className="text-xl font-bold">
          Last {DAYS} days
        </h2>
        <p>
          <span className="tabular font-bold">
            {progress.totals.done} of {progress.totals.planned}
          </span>{" "}
          planned exercises done ({percent(progress.totals.adherence)}), on {progress.totals.activeDays} days.
        </p>
        <AdherenceChart days={progress.days} />
        <details>
          <summary className="min-h-11 cursor-pointer py-2 font-bold text-mint">Show as table</summary>
          <DayTable days={progress.days} />
        </details>
        <p className="text-ink-soft">
          Counts are what the patient saved in the app. A day with nothing saved shows as none done; missing days are
          never filled in.
        </p>
      </section>

      <section aria-labelledby="results-heading" className="flex flex-col gap-3">
        <h2 id="results-heading" className="text-xl font-bold">
          Recent exercises
        </h2>
        {recentResults.length === 0 ? (
          <p className="text-ink-soft">Nothing saved yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[40rem] border-collapse text-left">
              <thead>
                <tr className="border-b-2 border-ink">
                  {["When", "Exercise", "Done", "How it felt", "Counted by"].map((label) => (
                    <th key={label} scope="col" className="px-3 py-2 font-bold">
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {recentResults.map((r) => (
                  <tr key={r.id} className="border-b border-ink/15">
                    <td className="px-3 py-2">{formatDateTime(r.savedAt)}</td>
                    <td className="px-3 py-2">{exerciseName(r.exerciseId)}</td>
                    <td className="tabular px-3 py-2">
                      {amount(r)}
                      {r.stoppedEarly && <span className="block text-ink-soft">stopped early</span>}
                    </td>
                    <td className="px-3 py-2">{FEELINGS[r.feeling] ?? "—"}</td>
                    <td className="px-3 py-2">{r.mode === "live" ? "Camera" : "Patient tapped"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="contact-heading" className="flex flex-col gap-2">
        <h2 id="contact-heading" className="text-xl font-bold">
          Emergency contact
        </h2>
        {emergencyContact ? (
          <p>
            {emergencyContact.name}
            {emergencyContact.relationship && ` (${emergencyContact.relationship})`} ·{" "}
            <a href={`tel:${emergencyContact.phone.replace(/[^\d+]/g, "")}`} className="tabular font-bold text-mint">
              {emergencyContact.phone}
            </a>
          </p>
        ) : (
          <p className="text-ink-soft">The patient hasn’t added one.</p>
        )}
      </section>
    </div>
  );
}

function amount(result) {
  const parts = result.sides.map((s) => {
    const value = result.kind === "hold" ? `${Math.round(s.seconds)} s` : `${s.reps}`;
    return s.side ? `${s.side} ${value}` : value;
  });
  return `${parts.join(", ")}${result.kind === "hold" ? "" : " reps"}`;
}

function PlanTable({ items, empty, showStart }) {
  if (!items.length) return <p className="text-ink-soft">{empty}</p>;
  return (
    <table className="w-full max-w-3xl border-collapse text-left">
      <thead>
        <tr className="border-b-2 border-ink">
          <th scope="col" className="px-3 py-2 font-bold">#</th>
          <th scope="col" className="px-3 py-2 font-bold">Exercise</th>
          <th scope="col" className="px-3 py-2 font-bold">Target</th>
          <th scope="col" className="px-3 py-2 font-bold">Minutes</th>
          {showStart && <th scope="col" className="px-3 py-2 font-bold">Starts</th>}
        </tr>
      </thead>
      <tbody>
        {items.map((item, index) => (
          <tr key={item.id} className="border-b border-ink/15">
            <td className="tabular px-3 py-2">{index + 1}</td>
            <td className="px-3 py-2">{exerciseName(item.exerciseId)}</td>
            <td className="px-3 py-2">{describeTarget(getExercise(item.exerciseId), item.target) || JSON.stringify(item.target)}</td>
            <td className="tabular px-3 py-2">{item.minutes}</td>
            {showStart && <td className="px-3 py-2">{formatDay(item.startDate)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Unwell reports, newest first. Each stays "to acknowledge" until a clinician marks it seen. */
function UnwellReports({ patientId, reports, onAcknowledged }) {
  const [busy, setBusy] = useState(null);
  const [message, setMessage] = useState("");
  const waiting = reports.filter((r) => !r.acknowledgedAt).length;

  async function acknowledge(report) {
    setBusy(report.id);
    setMessage("");
    try {
      const result = await acknowledgeUnwellReport(patientId, report.id);
      onAcknowledged(result);
      setMessage(
        `Acknowledged the report from ${formatDateTime(report.reportedAt)}.` +
          (result.unacknowledgedUnwell ? ` ${result.unacknowledgedUnwell} still to acknowledge.` : " None left to acknowledge."),
      );
    } catch {
      setMessage("Couldn’t acknowledge that report. Try again.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <section
      aria-labelledby="unwell-heading"
      className={`rounded-control border-2 p-4 ${waiting ? "border-vermilion" : "border-ink/20"}`}
    >
      <h2 id="unwell-heading" className={`text-xl font-bold ${waiting ? "text-vermilion" : ""}`}>
        Felt unwell ({reports.length}){waiting ? ` · ${waiting} to acknowledge` : ""}
      </h2>
      <ul className="mt-3 flex flex-col divide-y divide-ink/15">
        {reports.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
            <span>
              <span className="font-bold">{formatDateTime(r.reportedAt)}</span>
              {r.exerciseId && ` · during ${exerciseName(r.exerciseId).toLowerCase()}`}
              {r.details?.note && ` · “${r.details.note}”`}
            </span>
            {r.acknowledgedAt ? (
              <span className="text-ink-soft">
                Acknowledged{r.acknowledgedBy ? ` by ${r.acknowledgedBy.firstName}` : ""}, {formatDateTime(r.acknowledgedAt)}
              </span>
            ) : (
              <SmallButton
                onClick={() => acknowledge(r)}
                disabled={busy !== null}
                aria-label={`Acknowledge the report from ${formatDateTime(r.reportedAt)}`}
              >
                {busy === r.id ? "Saving…" : "Acknowledge"}
              </SmallButton>
            )}
          </li>
        ))}
      </ul>
      <p aria-live="polite" className="mt-2 font-bold">{message}</p>
      <p className="mt-1 text-ink-soft">
        The patient was shown their emergency contact and when to call 911. Nobody was alerted automatically.
      </p>
    </section>
  );
}

/** Planned (outline) vs done (solid) per day, unwell days marked. Bars, not colour alone: heights carry it. */
function AdherenceChart({ days }) {
  const max = Math.max(1, ...days.map((d) => Math.max(d.planned, d.done)));
  const W = 760, H = 200, left = 36, bottom = 36, top = 16, plotH = H - top - bottom;
  const step = (W - left - 8) / days.length;
  const bar = Math.max(6, step - 6);
  const y = (v) => top + plotH - (v / max) * plotH;
  const ticks = Array.from({ length: max + 1 }, (_, i) => i).filter((v) => max <= 6 || v % 2 === 0);
  return (
    <figure className="max-w-4xl">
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
                <rect x={x} y={y(d.planned)} width={bar} height={y(0) - y(d.planned)} fill="none" stroke="var(--color-ink-soft)" strokeWidth="1.5" rx="2" />
              )}
              {d.done > 0 && (
                <rect x={x + 3} y={y(d.done)} width={bar - 6} height={y(0) - y(d.done)} fill="var(--color-mint)" rx="1.5" />
              )}
              {d.unwell > 0 && (
                <text x={x + bar / 2} y={y(Math.max(d.planned, d.done)) - 4} textAnchor="middle" fontSize="13" fontWeight="700" fill="var(--color-vermilion)">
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
      <figcaption className="mt-1 flex flex-wrap gap-x-6 gap-y-1 text-ink-soft">
        <span><span aria-hidden="true" className="mr-1 inline-block size-3 border-2 border-ink-soft align-middle" /> Planned</span>
        <span><span aria-hidden="true" className="mr-1 inline-block size-3 bg-mint align-middle" /> Done</span>
        <span><span aria-hidden="true" className="mr-1 font-bold text-vermilion">!</span> Felt unwell that day</span>
        <span>No outline: nothing planned</span>
      </figcaption>
    </figure>
  );
}

function DayTable({ days }) {
  return (
    <div className="max-h-96 overflow-y-auto">
      <table className="mt-2 w-full max-w-xl border-collapse text-left">
        <thead className="sticky top-0 bg-ground">
          <tr className="border-b-2 border-ink">
            {["Day", "Planned", "Done", "Extra", "Felt unwell"].map((label) => (
              <th key={label} scope="col" className="px-3 py-2 font-bold">{label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[...days].reverse().map((d) => (
            <tr key={d.date} className="border-b border-ink/15">
              <th scope="row" className="px-3 py-1.5 font-normal">{formatDay(d.date, { weekday: "short", month: "short", day: "numeric" })}</th>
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
