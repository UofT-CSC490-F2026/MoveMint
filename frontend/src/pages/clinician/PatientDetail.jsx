import { Fragment, useCallback, useEffect, useId, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { acknowledgeUnwellReport, addNote, approveBaseline, getPatientDetail, joinCareTeam, setPatientBirthYear } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import CareTeam from "@/components/clinician/CareTeam.jsx";
import { getExercise } from "@/data/exercises.js";
import { describeForClinician } from "@/lib/prescription.js";
import AccessHistory from "@/pages/clinician/AccessHistory.jsx";
import ExerciseTrends from "@/components/clinician/ExerciseTrends.jsx";
import Programme from "@/pages/clinician/Programme.jsx";
import { AlertIcon, CheckIcon } from "@/components/Icons.jsx";
import { Flags, LoadState, SCROLL_FOCUS, SmallButton, ago, formatDate, formatDateTime, formatDay, percent } from "@/components/clinician/common.jsx";

const DAYS = 28;
const exerciseName = (id) => getExercise(id)?.name ?? id;
const FEELINGS = { easy: "Easy", just_right: "Just right", hard: "Hard" };

export default function PatientDetail() {
  const auth = useAuth();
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

  const { patient, reasons, unacknowledgedUnwell, emergencyContact, plan, progress, recentResults, unwellReports, notes = [],
    planHistory = [], baselines = [], myAccess = "full", mainClinician = null } = state.data;
  // What the viewer may do (the server checks it too): full, view (read and add notes), or a head of the
  // clinic not on the care team (read only, until they join it).
  const can = { edit: myAccess === "full", note: myAccess !== "head", hand: mainClinician?.id === auth.user.id };
  const head = auth.user.clinic?.myRole === "head";
  const noteAdded = (note) => setState((s) => ({ ...s, data: { ...s.data, notes: [note, ...(s.data.notes ?? [])] } }));
  const yearSaved = (year) => setState((s) => ({ ...s, data: { ...s.data, patient: { ...s.data.patient, ...year } } }));

  // A baseline approved here (done together in clinic) updates the page in place.
  const introduced = (baseline) =>
    setState((s) => {
      const list = s.data.baselines.map((b) =>
        b.exerciseId === baseline.exerciseId ? { ...b, status: "approved", baseline } : b,
      );
      const today = new Set(s.data.plan.current.map((i) => i.exerciseId));
      const stillLocked = list.some((b) => b.status === "needed" && today.has(b.exerciseId));
      return {
        ...s,
        data: {
          ...s.data,
          baselines: list,
          reasons: stillLocked ? s.data.reasons : s.data.reasons.filter((r) => r !== "needs_baseline"),
        },
      };
    });

  // An acknowledgement updates this page in place (and the flag clears once none are left).
  const acknowledged = ({ report, unacknowledgedUnwell: left }) =>
    setState((s) => {
      const reports = s.data.unwellReports.map((r) => (r.id === report.id ? report : r));
      const otherReasons = s.data.reasons.filter((r) => !["unwell", "possible_fall"].includes(r));
      const reason = reports.some((r) => !r.acknowledgedAt && r.details?.kind === "suspected_fall") ? "possible_fall" : "unwell";
      return { ...s, data: { ...s.data, unwellReports: reports, unacknowledgedUnwell: left,
        reasons: left ? [reason, ...otherReasons] : otherReasons } };
    });
  // Introducing an exercise in clinic is something to do now when it blocks today's plan; otherwise it is a record.
  const baselineNeeded = baselines.some((b) => b.status === "needed");
  const baselineSection = baselines.length > 0 && (
    <Baselines patientId={patient.id} firstName={patient.firstName} baselines={baselines} onApproved={introduced}
      canEdit={can.edit} />
  );

  // Laid out for triage: who they are and how to reach them, what needs acting on, the numbers at a glance,
  // then the evidence (adherence, sessions, trends) beside the plan and notes. Records are folded away.
  return (
    <div className="flex flex-col gap-6 text-base">
      <div className="flex flex-col gap-4">
        <Link to="/clinician/patients" className="self-start text-sm font-bold text-mint">
          ← All patients
        </Link>
        <header className="flex flex-wrap items-start justify-between gap-x-8 gap-y-4 border-b border-ink/15 pb-5">
          <div className="flex min-w-0 flex-col gap-2">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <h1 className="text-[2rem] font-bold leading-tight tracking-[-0.01em]">{patient.firstName}</h1>
              <Flags reasons={reasons} unacknowledged={unacknowledgedUnwell} />
            </div>
            <div className="flex min-h-9 flex-wrap items-center gap-x-2 gap-y-1 text-sm text-ink-soft">
              <BirthYear patient={patient} onSaved={yearSaved} canEdit={can.edit} />
              <span aria-hidden="true">·</span>
              <span>Joined {formatDate(patient.joinedAt)}</span>
              <span aria-hidden="true">·</span>
              <span>Time zone {patient.timezone}</span>
              {state.data.asOf && (
                <>
                  <span aria-hidden="true">·</span>
                  <span>Updated {formatDateTime(state.data.asOf)}</span>
                </>
              )}
            </div>
          </div>
          <EmergencyContact contact={emergencyContact} />
        </header>
        {!can.edit && <AccessNote access={myAccess} patient={patient} onJoined={load} />}
        {location.state?.notice && (
          <p role="status" className="rounded-lg border border-mint bg-mint-pale px-4 py-3 font-bold">
            {location.state.notice}
          </p>
        )}
      </div>

      {unwellReports.length > 0 && (
        <UnwellReports patientId={patient.id} reports={unwellReports} onAcknowledged={acknowledged} canAcknowledge={can.edit} />
      )}

      {baselineNeeded && <div className={CARD}>{baselineSection}</div>}

      <AtAGlance progress={progress} recentResults={recentResults} />

      <div className={CARD}>
        <CareTeam patientId={patient.id} firstName={patient.firstName} head={head} onChanged={load} />
      </div>

      {/* Two columns sharing two rows (subgrid): the chart beside the plan, recent exercises beside the notes,
          each pair the same height. Stacked on narrower screens. */}
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_26rem] xl:grid-rows-[auto_auto]">
        <div className="flex min-w-0 flex-col gap-6 xl:row-span-2 xl:grid xl:grid-rows-subgrid">
          <Panel
            id="trend-heading"
            title={`Last ${DAYS} days`}
            footnote="Counts are what the patient saved in the app. A day with nothing saved shows as none done; missing days are never filled in."
          >
            <AdherenceChart days={progress.days} />
            <details>
              <summary className="cursor-pointer py-1 text-sm font-bold text-mint">Show as table</summary>
              <DayTable days={progress.days} />
            </details>
          </Panel>

          <Panel id="results-heading" title="Recent exercises" className={PAIRED}>
            {recentResults.length === 0 ? (
              <p className="text-ink-soft">Nothing saved yet.</p>
            ) : (
              <div tabIndex={0} aria-label="Recent exercises, scrollable"
                className={`-mx-5 max-h-[28rem] min-h-0 flex-1 overflow-auto px-5 xl:max-h-none ${SCROLL_FOCUS}`}>
                <table className="w-full min-w-[40rem] border-collapse text-left">
                  <thead className="sticky top-0 z-10 bg-white">
                    <tr className={HEAD_ROW}>
                      {["When", "Exercise", "Done", "How it felt", "Counted by"].map((label) => (
                        <th key={label} scope="col" className={TH}>
                          {label}
                        </th>
                      ))}
                      <th scope="col" className={TH}>
                        <span className="sr-only">Session</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {recentResults.map((r) => (
                      <ResultRow key={r.id} result={r} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

        </div>

        <aside aria-label="Plan and notes" className="flex min-w-0 flex-col gap-6 xl:row-span-2 xl:grid xl:grid-rows-subgrid">
          <Panel
            id="plan-heading"
            title={`Plan for today (${formatDay(plan.today)})`}
            action={
              can.edit ? (
                <Link
                  to={`/clinician/patients/${patient.id}/plan`}
                  className="inline-flex min-h-11 items-center rounded-control bg-mint px-4 font-bold text-ground no-underline hover:bg-mint-deep"
                >
                  Change plan
                </Link>
              ) : (
                <SmallButton variant="primary" disabled>Change plan</SmallButton>
              )
            }
          >
            <PlanTable items={plan.current} empty="Nothing planned today." />
            {plan.upcoming.length > 0 && (
              <>
                <h3 className="text-sm font-bold text-ink-soft">Starting later</h3>
                <PlanTable items={plan.upcoming} showStart />
              </>
            )}
            <PlanHistory changes={planHistory} />
          </Panel>

          <Notes patientId={patient.id} firstName={patient.firstName} notes={notes} onAdded={noteAdded} canAdd={can.note} />
        </aside>
      </div>

      {/* Full width, below the plan and notes: one exercise per row, so the charts and tables have room. */}
      <div className={CARD}>
        <ExerciseTrends patientId={patient.id} />
      </div>

      <details className={`group ${CARD} p-0`}>
        <summary className="flex min-h-12 cursor-pointer list-none items-center gap-3 px-5 py-3 text-lg font-bold [&::-webkit-details-marker]:hidden">
          <span aria-hidden="true" className="inline-block text-ink-soft transition-transform group-open:rotate-90">▸</span>
          Records: first session in clinic, programme and access history
        </summary>
        <div className="flex flex-col gap-8 border-t border-ink/15 p-5">
          {!baselineNeeded && baselineSection}
          <Programme
            patient={patient}
            canEdit={can.edit}
            canHandOver={can.hand}
            onChanged={(status) =>
              setState((s) => ({
                ...s,
                data: {
                  ...s.data,
                  patient: { ...s.data.patient, ...status },
                  reasons: status.status === "active" ? s.data.reasons : s.data.unacknowledgedUnwell ? ["unwell"] : [],
                },
              }))
            }
          />
          <AccessHistory patientId={patient.id} />
        </div>
      </details>
    </div>
  );
}

/** Why the change buttons are off: view-only access, or a head who isn't on the care team (who can join it). */
function AccessNote({ access, patient, onJoined }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function join() {
    setBusy(true);
    setError("");
    try {
      await joinCareTeam(patient.id);
      onJoined();
    } catch (failure) {
      setError(failure.message || "Couldn’t add you. Try again.");
      setBusy(false);
    }
  }
  return (
    <div role="note" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-ink/25 bg-ground-deep px-4 py-3">
      <p>
        {access === "view"
          ? `You have view-only access to ${patient.firstName}: you can read their record and add notes. A head of the clinic can give you full access.`
          : `You can see ${patient.firstName} as a head of the clinic. To change anything, add yourself to their care team first.`}
      </p>
      {access === "head" && (
        <SmallButton variant="primary" onClick={join} disabled={busy}>{busy ? "Adding…" : "Add me to the care team"}</SmallButton>
      )}
      {error && <p role="alert" className="w-full font-bold text-vermilion">{error}</p>}
    </div>
  );
}

// One visual language for every block on the page: a quiet card, a bold heading with its action on the
// right, and any caveats as a small footnote rather than a paragraph in the way.
const CARD = "rounded-xl border border-ink/15 bg-white/70 p-5";
const HEAD_ROW = "border-b border-ink/25";
const TH = "px-3 py-2 text-sm font-bold text-ink-soft";
// Recent exercises and Notes sit side by side at this height on wide screens; their lists scroll inside.
const PAIRED = "xl:h-[36rem]";

function Panel({ id, title, action, footnote, className = "", children }) {
  return (
    <section aria-labelledby={id} className={`flex min-h-0 flex-col gap-4 ${CARD} ${className}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id={id} className="text-lg font-bold">
          {title}
        </h2>
        {action}
      </div>
      {children}
      {footnote && <p className="text-sm text-ink-soft">{footnote}</p>}
    </section>
  );
}

/** Who to call, at the top of the page (most needed when an unwell report is open). */
function EmergencyContact({ contact }) {
  return (
    <section aria-labelledby="contact-heading" className="flex flex-col gap-0.5 rounded-lg border border-ink/15 bg-white/70 px-4 py-3">
      <h2 id="contact-heading" className="text-sm font-bold text-ink-soft">
        Emergency contact
      </h2>
      {contact ? (
        <p>
          {contact.name}
          {contact.relationship && ` (${contact.relationship})`} ·{" "}
          <a href={`tel:${contact.phone.replace(/[^\d+]/g, "")}`} className="tabular whitespace-nowrap font-bold text-mint">
            {contact.phone}
          </a>
          {contact.email && (
            <>
              {" · "}
              <a href={`mailto:${contact.email}`} className="break-all font-bold text-mint">
                {contact.email}
              </a>
            </>
          )}
        </p>
      ) : (
        <p className="text-ink-soft">The patient hasn’t added one.</p>
      )}
    </section>
  );
}

/**
 * The numbers at a glance, all from data already on the page: this week, the last 28 days, the last
 * exercise, and how the last few sessions felt. Words with every number; nothing estimated.
 */
function AtAGlance({ progress, recentResults }) {
  const week = progress.days.slice(-7);
  const planned = week.reduce((sum, d) => sum + d.planned, 0);
  const done = week.reduce((sum, d) => sum + d.done, 0);
  const felt = recentResults.slice(0, 5).map((r) => r.feeling).filter(Boolean);
  const count = (f) => felt.filter((x) => x === f).length;
  const tiles = [
    ["This week", planned ? `${done} of ${planned}` : "Nothing planned", planned ? `${percent(done / planned)} done, last 7 days` : "last 7 days"],
    [`Last ${DAYS} days`, percent(progress.totals.adherence), `${progress.totals.done} of ${progress.totals.planned} done`],
    ["Last exercise", ago(progress.lastActivityAt), progress.lastActivityAt ? formatDateTime(progress.lastActivityAt) : "Nothing saved yet"],
    ["How it felt", felt.length ? `${count("hard")} hard` : "—",
      felt.length ? `of the last ${felt.length}: ${count("easy")} easy, ${count("just_right")} just right` : "No answers yet"],
  ];
  return (
    <section aria-label="At a glance">
      <dl className="grid overflow-hidden rounded-xl border border-ink/15 bg-white/70 sm:grid-cols-2 xl:grid-cols-4">
        {tiles.map(([label, value, detail]) => (
          <div key={label} className="flex flex-col gap-0.5 border-ink/15 px-5 py-4 [&:not(:first-child)]:border-t sm:[&:nth-child(2)]:border-t-0 sm:[&:nth-child(even)]:border-l xl:[&:not(:first-child)]:border-t-0 xl:[&:not(:first-child)]:border-l">
            <dt className="text-sm font-bold text-ink-soft">{label}</dt>
            <dd className="tabular text-2xl font-bold leading-tight">{value}</dd>
            <dd className="text-sm text-ink-soft">{detail}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

const HOW = {
  camera: (b) => `Practised with the camera, ${b.usableReps} clear reps`,
  in_person: () => "Done together in clinic",
  carried_over: () => "Already doing it before first sessions were recorded",
};

/**
 * Introduced in clinic: each plan exercise must be shown to the patient (and, with the camera, recorded as
 * their baseline) before they can do it at home.
 */
function Baselines({ patientId, firstName, baselines, onApproved, canEdit = true }) {
  const needed = baselines.filter((b) => b.status === "needed").length;
  return (
    <section aria-labelledby="baselines-heading" className="flex flex-col gap-3">
      <h2 id="baselines-heading" className="text-lg font-bold">
        First session in clinic
      </h2>
      <p className="max-w-3xl">
        {needed
          ? `${firstName} can’t do ${needed === 1 ? "1 exercise" : `${needed} exercises`} at home until you’ve introduced ${needed === 1 ? "it" : "them"} in clinic.`
          : `Every exercise has been introduced, so ${firstName} can do them all at home.`}{" "}
        For exercises the camera can count, practise together in front of the camera and approve once they’ve done 3
        careful reps safely.
      </p>
      <ul className="flex max-w-3xl flex-col divide-y divide-ink/15 border-y border-ink/15">
        {baselines.map((entry) => (
          <BaselineRow key={entry.exerciseId} patientId={patientId} entry={entry} onApproved={onApproved} canEdit={canEdit} />
        ))}
      </ul>
    </section>
  );
}

function BaselineRow({ patientId, entry, onApproved, canEdit }) {
  const [confirming, setConfirming] = useState(false);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const noteId = useId();
  const { exerciseId, camera, status, baseline } = entry;
  const approved = status === "approved";

  async function markDone() {
    setSaving(true);
    setError("");
    try {
      onApproved(await approveBaseline(patientId, { exerciseId, note: note.trim() || undefined }));
      setConfirming(false);
    } catch {
      setError("Couldn’t save that. Try again.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <li className="flex flex-col gap-2 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-bold">{exerciseName(exerciseId)}</p>
          <p className="flex items-center gap-1.5">
            {approved ? (
              <>
                <CheckIcon className="size-5 shrink-0 text-mint" /> Introduced
                <span className="text-ink-soft">
                  {" "}
                  · {HOW[baseline.method]?.(baseline) ?? baseline.method} · {formatDate(baseline.approvedAt)}
                  {baseline.approvedBy && ` by ${baseline.approvedBy.firstName}`}
                </span>
              </>
            ) : (
              <>
                <AlertIcon className="size-5 shrink-0" /> Not introduced yet: locked at home
              </>
            )}
          </p>
          {baseline?.note && <p className="text-ink-soft">“{baseline.note}”</p>}
        </div>
        {!canEdit ? null : camera ? (
          <Link
            to={`/clinician/patients/${patientId}/baseline/${exerciseId}`}
            className={[
              "inline-flex min-h-11 items-center rounded-control border-2 px-4 font-bold no-underline",
              approved ? "border-ink text-ink hover:bg-ground-deep" : "border-mint bg-mint text-ground hover:bg-mint-deep",
            ].join(" ")}
          >
            {approved ? "Practise again" : "Practise with camera"}
          </Link>
        ) : (
          !approved &&
          !confirming && (
            <SmallButton variant="primary" onClick={() => setConfirming(true)}>
              Mark as done together
            </SmallButton>
          )
        )}
      </div>
      {confirming && (
        <div className="flex max-w-xl flex-col gap-2 rounded-control border-2 border-ink p-3">
          <p>Only mark this once you’ve done the exercise with the patient and they can do it safely on their own.</p>
          <label htmlFor={noteId} className="font-bold">
            Note (optional)
          </label>
          <input
            id={noteId}
            value={note}
            maxLength={1000}
            onChange={(e) => setNote(e.target.value)}
            className={`min-h-11 rounded-lg border-2 border-ink/40 bg-ground px-3`}
          />
          {error && (
            <p role="alert" className="font-bold">
              {error}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <SmallButton variant="primary" onClick={markDone} disabled={saving}>
              {saving ? "Saving…" : "Yes, done together in clinic"}
            </SmallButton>
            <SmallButton onClick={() => setConfirming(false)} disabled={saving}>
              Cancel
            </SmallButton>
          </div>
        </div>
      )}
    </li>
  );
}

/** One saved exercise; a camera one can open its session summary underneath. */
function ResultRow({ result: r }) {
  const [open, setOpen] = useState(false);
  const detailsId = useId();
  const summary = r.liveSummary;
  return (
    <Fragment>
      <tr className={`align-top ${open ? "" : "border-b border-ink/10"}`}>
        <td className="px-3 py-2">{formatDateTime(r.savedAt)}</td>
        <td className="px-3 py-2">{exerciseName(r.exerciseId)}</td>
        <td className="tabular px-3 py-2">
          {amount(r)}
          {r.stoppedEarly && <span className="block text-ink-soft">stopped early</span>}
        </td>
        <td className="px-3 py-2">{FEELINGS[r.feeling] ?? "—"}</td>
        <td className="px-3 py-2">{r.mode === "live" ? "Camera" : "Patient tapped"}</td>
        {/* No vertical padding: the 44px button's label then lines up with the other cells' first line. */}
        <td className="px-3 text-right">
          {summary && (
            <button
              type="button"
              aria-expanded={open}
              aria-controls={detailsId}
              onClick={() => setOpen((o) => !o)}
              className="inline-flex min-h-11 items-center gap-1 whitespace-nowrap text-sm font-bold text-mint underline underline-offset-4"
            >
              {open ? "Hide session" : "Show session"}
              <span aria-hidden="true" className="no-underline">{open ? "▴" : "▾"}</span>
            </button>
          )}
        </td>
      </tr>
      {summary && open && (
        <tr id={detailsId} className="border-b border-ink/15">
          <td colSpan={6} className="px-3 pb-4">
            <SessionSummary summary={summary} uploaded={Boolean(r.sessionId)} />
          </td>
        </tr>
      )}
    </Fragment>
  );
}

const clock = (ms) => {
  const seconds = Math.max(0, Math.round(ms / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
};
const TONES = { good: "Good", adjust: "Adjust", stop: "Stop" };
// What the form heuristics found (form-analysis-heuristic/form_heuristics/sit_to_stand.py RESPONSES).
const ISSUES = {
  extension: "Didn't stand fully", depth: "Didn't sit back far enough", trunk_lean: "Leaned forward",
  asymmetry: "Uneven legs", excessive_depth: "Sat too low", feet_too_narrow: "Feet too close",
  feet_too_wide: "Feet too wide", knee_valgus: "Knees falling inward", lateral_lean: "Leaned to the side",
  heel_lift: "Heels lifted", fast_descent: "Sat down too fast",
};
const issueLabel = (issue) => ISSUES[issue] ?? issue.replaceAll("_", " ");

/** What the browser counted and told the patient, from the session's start (after the standing check). */
function SessionSummary({ summary, uploaded }) {
  const start = summary.calibrationMs ?? 0;
  const since = (ms) => clock(ms - start);
  const lost = summary.feedback.filter((f) => f.text.startsWith("I can’t see you")).length;
  const times = summary.reps.map((r) => r.durationMs / 1000);
  const average = times.length ? times.reduce((a, b) => a + b, 0) / times.length : null;
  return (
    <div className="grid gap-4 rounded-control bg-ground-deep p-4 md:grid-cols-2">
      <div>
        <h3 className="font-bold">Reps, as counted live</h3>
        {summary.reps.length === 0 ? (
          <p className="text-ink-soft">None counted.</p>
        ) : (
          <>
            <p className="text-ink-soft">
              {summary.reps.length} reps · about {average.toFixed(1)} s each
              {times.length > 1 && ` (fastest ${Math.min(...times).toFixed(1)} s, slowest ${Math.max(...times).toFixed(1)} s)`}
            </p>
            <table className="mt-2 border-collapse text-left">
              <caption className="sr-only">Each rep</caption>
              <thead>
                <tr className="border-b border-ink">
                  <th scope="col" className="py-1 pr-4">Rep</th>
                  <th scope="col" className="py-1 pr-4">At</th>
                  <th scope="col" className="py-1">Took</th>
                </tr>
              </thead>
              <tbody className="tabular">
                {summary.reps.map((rep) => (
                  <tr key={rep.rep}>
                    <td className="py-0.5 pr-4">{rep.rep}</td>
                    <td className="py-0.5 pr-4">{since(rep.atMs)}</td>
                    <td className="py-0.5">{(rep.durationMs / 1000).toFixed(1)} s</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>
      <div>
        <h3 className="font-bold">What the patient was told</h3>
        {lost > 0 && (
          <p className="text-ink-soft">
            Lost sight of them {lost === 1 ? "once" : `${lost} times`}; counting paused until they were back.
          </p>
        )}
        <ol className="mt-2 flex flex-col gap-1">
          {summary.feedback.map((f, index) => (
            <li key={index} className="flex gap-3">
              <span className="tabular w-12 shrink-0 text-ink-soft">{since(f.atMs)}</span>
              <span className="w-16 shrink-0 font-bold">{TONES[f.tone] ?? f.tone}</span>
              <span>{f.text}</span>
            </li>
          ))}
        </ol>
      </div>
      {/* Sessions saved before this list existed don't have it. */}
      {summary.incomplete && <IncompleteReps entries={summary.incomplete} since={since} />}
      <p className="text-ink-soft md:col-span-2">
        {uploaded
          ? "Joint positions were uploaded for measuring."
          : "Joint positions haven’t arrived yet, so this session hasn’t been measured."}{" "}
        Times are from when counting started.
      </p>
    </div>
  );
}

/** Attempts the form check didn't count, with what the coach said: where the patient may be struggling. */
function IncompleteReps({ entries, since }) {
  return (
    <div className="md:col-span-2">
      <h3 className="font-bold">Reps not counted</h3>
      {entries.length === 0 ? (
        <p className="text-ink-soft">None. Every checked attempt counted.</p>
      ) : (
        <>
          <p className="text-ink-soft">
            {entries.length === 1 ? "1 attempt" : `${entries.length} attempts`} didn’t pass the form check.
          </p>
          <ol className="mt-2 flex flex-col gap-1">
            {entries.map((entry) => (
              <li key={entry.repIndex} className="flex gap-3">
                <span className="tabular w-12 shrink-0 text-ink-soft">{since(entry.atMs)}</span>
                <span className="w-48 shrink-0 font-bold">{entry.issue ? issueLabel(entry.issue) : "Form not counted"}</span>
                <span>{entry.cue ? `Coach: “${entry.cue}”` : <span className="text-ink-soft">No spoken cue</span>}</span>
              </li>
            ))}
          </ol>
        </>
      )}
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
    <table className="w-full border-collapse text-left">
      <thead>
        <tr className={HEAD_ROW}>
          <th scope="col" className={TH}>#</th>
          <th scope="col" className={TH}>Exercise</th>
          <th scope="col" className={TH}>Prescription</th>
          <th scope="col" className={TH}>Min</th>
          {showStart && <th scope="col" className={TH}>Starts</th>}
        </tr>
      </thead>
      <tbody>
        {items.map((item, index) => (
          <tr key={item.id} className="border-b border-ink/10 last:border-b-0">
            <td className="tabular px-3 py-2 text-ink-soft">{index + 1}</td>
            <td className="px-3 py-2">{exerciseName(item.exerciseId)}</td>
            <td className="px-3 py-2">{describeForClinician(getExercise(item.exerciseId), item) || JSON.stringify(item.target)}</td>
            <td className="tabular px-3 py-2">{item.minutes}</td>
            {showStart && <td className="px-3 py-2">{formatDay(item.startDate)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const NOTE_MAX = 2000;

/** Clinicians' notes, newest first. Add-only, so the record can be trusted. */
function Notes({ patientId, firstName, notes, onAdded, canAdd = true }) {
  const [body, setBody] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState("");
  const id = useId();

  async function save(event) {
    event.preventDefault();
    if (!body.trim()) return setError("Write something first.");
    setError("");
    setSaved("");
    setSaving(true);
    try {
      onAdded(await addNote(patientId, body.trim()));
      setBody("");
      setSaved("Note saved.");
    } catch {
      setError("Couldn’t save the note. Your text is still here; try again.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section aria-labelledby="notes-heading" className={`flex min-h-0 flex-col gap-4 ${CARD} ${PAIRED}`}>
      <h2 id="notes-heading" className="text-lg font-bold">
        Notes
      </h2>
      {!canAdd && <p className="text-sm text-ink-soft">Join {firstName}’s care team to add notes.</p>}
      {canAdd && <form onSubmit={save} noValidate className="flex max-w-3xl shrink-0 flex-col gap-2">
        <label htmlFor={`${id}-body`} className="text-sm font-bold">
          Add a note about {firstName}
        </label>
        <textarea
          id={`${id}-body`}
          rows={3}
          maxLength={NOTE_MAX}
          value={body}
          onChange={(event) => setBody(event.target.value)}
          aria-invalid={error ? true : undefined}
          aria-describedby={`${id}-hint ${id}-count${error ? ` ${id}-error` : ""}`}
          className={`rounded-lg border-2 border-ink/40 bg-ground p-3`}
        />
        <div className="flex flex-wrap items-center justify-between gap-3">
          <SmallButton type="submit" variant="primary" disabled={saving}>
            {saving ? "Saving…" : "Save note"}
          </SmallButton>
          <span id={`${id}-count`} className="tabular text-sm text-ink-soft">
            {body.length} of {NOTE_MAX} characters
          </span>
        </div>
        <p id={`${id}-hint`} className="text-sm text-ink-soft">
          Notes can’t be edited or deleted. To correct one, add a new note.
        </p>
        {error && (
          <p id={`${id}-error`} role="alert" className="font-bold">
            {error}
          </p>
        )}
        <p aria-live="polite" className="text-sm font-bold empty:hidden">{saved}</p>
      </form>}
      {notes.length === 0 ? (
        <p className="text-ink-soft">No notes yet.</p>
      ) : (
        <ol aria-label="Notes, newest first" tabIndex={0}
          className={`-mx-5 flex max-h-[24rem] min-h-0 max-w-3xl flex-1 flex-col divide-y divide-ink/15 overflow-y-auto border-t border-ink/15 px-5 xl:max-h-none ${SCROLL_FOCUS}`}>
          {notes.map((note) => (
            <li key={note.id} className="py-3">
              <p className="text-sm text-ink-soft">
                <span className="font-bold text-ink">{note.author?.firstName ?? "A former clinician"}</span> ·{" "}
                {formatDateTime(note.createdAt)}
              </p>
              <p className="mt-1 whitespace-pre-wrap [overflow-wrap:anywhere]">{note.body}</p>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

/** Who changed the plan, when, from which day, and to what. */
function PlanHistory({ changes }) {
  if (!changes.length) return <p className="text-sm text-ink-soft">No plan changes recorded yet.</p>;
  return (
    <details>
      <summary className="cursor-pointer py-1 text-sm font-bold text-mint">Plan history ({changes.length})</summary>
      <ol className="mt-1 flex max-w-3xl flex-col divide-y divide-ink/15">
        {changes.map((change) => (
          <li key={change.id} className="py-2 text-sm">
            <p>
              <span className="font-bold">{formatDateTime(change.createdAt)}</span> ·{" "}
              {change.author?.firstName ?? "A former clinician"} · from {formatDay(change.startDate)}
            </p>
            <p className="text-ink-soft">
              {change.items.length === 0
                ? "No exercises (rest days)"
                : change.items
                    .map((item) => `${exerciseName(item.exerciseId)}: ${describeForClinician(getExercise(item.exerciseId), item)}, ${item.minutes} min`)
                    .join(" · ")}
            </p>
          </li>
        ))}
      </ol>
    </details>
  );
}

/** Unwell reports, newest first. Each stays "to acknowledge" until a clinician marks it seen. */
function UnwellReports({ patientId, reports, onAcknowledged, canAcknowledge = true }) {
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
      className={`rounded-xl border bg-white/70 p-5 ${waiting ? "border-2 border-vermilion" : "border-ink/15"}`}
    >
      <h2 id="unwell-heading" className={`text-lg font-bold ${waiting ? "text-vermilion" : ""}`}>
        {reports.some((r) => r.details?.kind === "suspected_fall") ? "Safety reports" : "Felt unwell"} ({reports.length}){waiting ? ` · ${waiting} to acknowledge` : ""}
      </h2>
      <ul className="mt-3 flex flex-col divide-y divide-ink/15">
        {reports.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
            <span>
              <span className="font-bold">{formatDateTime(r.reportedAt)}</span>
              {r.details?.kind === "suspected_fall" && <span className="block font-bold text-vermilion">
                Possible fall (unconfirmed): {r.details.resolution === "requested_help" ? "asked for help" : "did not answer the check-in"}
              </span>}
              {r.exerciseId && ` · during ${exerciseName(r.exerciseId).toLowerCase()}`}
              {r.details?.note && ` · “${r.details.note}”`}
              <AlertsSent alerts={r.alerts} />
            </span>
            {r.acknowledgedAt ? (
              <span className="text-ink-soft">
                Acknowledged{r.acknowledgedBy ? ` by ${r.acknowledgedBy.firstName}` : ""}, {formatDateTime(r.acknowledgedAt)}
              </span>
            ) : (
              <SmallButton
                onClick={() => acknowledge(r)}
                disabled={busy !== null || !canAcknowledge}
                aria-label={`Acknowledge the report from ${formatDateTime(r.reportedAt)}`}
              >
                {busy === r.id ? "Saving…" : "Acknowledge"}
              </SmallButton>
            )}
          </li>
        ))}
      </ul>
      <p aria-live="polite" className="mt-2 font-bold empty:hidden">{message}</p>
      <p className="mt-2 text-sm text-ink-soft">
        The patient was shown their emergency contact and when to call 911. Alerts go to your alert email, and
        to the emergency contact by email if the patient agreed.
      </p>
    </section>
  );
}

const alertTo = (a) => a.to === "clinician" ? "Email to you"
  : a.to === "emergency_contact" ? `${a.channel === "sms" ? "Text" : "Email"} to their emergency contact` : a.to;
const ALERT_STATUS = {
  sent: () => "sent",
  logged: () => "not sent (test mode: logged only)",
  pending: () => "not sent yet",
  failed: (a) => `failed, retrying${a.error ? ` (${a.error})` : ""}`,
  skipped: (a) => `not sent${a.error ? `: ${a.error}` : ""}`,
};

/** What was sent about one report, in words (sent / not sent and why), never colour alone. */
function AlertsSent({ alerts = [] }) {
  if (!alerts.length) return <span className="block text-ink-soft">No alerts were sent for this report.</span>;
  return (
    <span className="mt-1 flex flex-col">
      {alerts.map((a, index) => (
        <span key={index} className={`flex items-center gap-1.5 ${a.status === "sent" ? "" : "font-bold"}`}>
          {a.status === "sent" ? <CheckIcon className="size-5 shrink-0 text-mint" /> : <AlertIcon className="size-5 shrink-0" />}
          {alertTo(a)}: {(ALERT_STATUS[a.status] ?? (() => a.status))(a)}
          {a.status === "sent" && a.sentAt && <span className="text-ink-soft"> · {formatDateTime(a.sentAt)}</span>}
        </span>
      ))}
    </span>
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
      <figcaption className="mt-1 flex flex-wrap gap-x-6 gap-y-1 text-sm text-ink-soft">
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
        <thead className="sticky top-0 bg-white">
          <tr className={HEAD_ROW}>
            {["Day", "Planned", "Done", "Extra", "Felt unwell"].map((label) => (
              <th key={label} scope="col" className={TH}>{label}</th>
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

/**
 * Age from the year of birth ("About 78, born 1948"), with Add or Change: for patients who joined before
 * it was asked, or to fix a mistake. Saved on the patient's record and audit-logged.
 */
function BirthYear({ patient, onSaved, canEdit = true }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const id = useId();
  const known = patient.birthYear !== null && patient.birthYear !== undefined;

  async function save(event) {
    event.preventDefault();
    if (!/^\d{4}$/.test(draft.trim())) {
      setError("Enter a year with 4 numbers, like 1948.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      onSaved(await setPatientBirthYear(patient.id, Number(draft.trim())));
      setEditing(false);
    } catch (failure) {
      setError(failure.message || "Couldn’t save it. Try again.");
    } finally {
      setBusy(false);
    }
  }

  if (!editing) {
    return (
      <span className="inline-flex flex-wrap items-center gap-x-2">
        {known ? (
          <span><span className="font-bold text-ink">About {patient.age}</span> (born {patient.birthYear})</span>
        ) : (
          <span>Year of birth not given</span>
        )}
        {canEdit && <button type="button" onClick={() => (setDraft(known ? String(patient.birthYear) : ""), setError(""), setEditing(true))}
          aria-label={known ? `Change ${patient.firstName}’s year of birth` : `Add ${patient.firstName}’s year of birth`}
          className="min-h-6 font-bold text-mint underline underline-offset-4">
          {known ? "Change" : "Add"}
        </button>}
      </span>
    );
  }
  // Edited in place on the header line: same height as the text around it, Save and Cancel beside the field.
  return (
    <form onSubmit={save} noValidate className="inline-flex flex-wrap items-center gap-2 text-ink">
      <label htmlFor={id} className="font-bold">
        Year of birth
      </label>
      <input id={id} type="text" inputMode="numeric" maxLength={4} autoFocus value={draft} placeholder="1948"
        onChange={(event) => setDraft(event.target.value)} aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        onKeyDown={(event) => event.key === "Escape" && setEditing(false)}
        className={`tabular h-9 w-20 rounded-md border-2 border-ink/40 bg-ground px-2 text-base`} />
      <button type="submit" disabled={busy}
        className="h-9 rounded-md bg-mint px-3 font-bold text-ground hover:bg-mint-deep disabled:cursor-not-allowed disabled:opacity-60">
        {busy ? "Saving…" : "Save"}
      </button>
      <button type="button" onClick={() => setEditing(false)}
        className="h-9 rounded-md border border-ink/30 px-3 font-bold hover:bg-ground-deep">
        Cancel
      </button>
      {error && <span id={`${id}-error`} role="alert" className="font-bold text-vermilion">{error}</span>}
    </form>
  );
}
