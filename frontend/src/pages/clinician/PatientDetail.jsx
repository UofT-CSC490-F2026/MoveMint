import { Link, useLocation, useParams } from "react-router-dom";
import { getPatientDetail } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import CareTeam from "@/components/clinician/CareTeam.jsx";
import AccessHistory from "@/components/clinician/patient-detail/AccessHistory.jsx";
import ExerciseTrends from "@/components/clinician/ExerciseTrends.jsx";
import Programme from "@/components/clinician/patient-detail/Programme.jsx";
import { Flags, LoadState, SCROLL_FOCUS, SmallButton } from "@/components/clinician/common.jsx";
import { ago, formatDate, formatDateTime, formatDay, percent } from "@/lib/format.js";
import { useLoad } from "@/hooks/useLoad.js";
import Card from "@/components/ui/Card.jsx";
import { Th } from "@/components/ui/Table.jsx";
import PageTitle from "@/components/ui/PageTitle.jsx";
import { HEAD_ROW, PAIRED, Panel } from "@/components/clinician/patient-detail/shared.jsx";
import { AccessNote } from "@/components/clinician/patient-detail/AccessNote.jsx";
import { Baselines } from "@/components/clinician/patient-detail/Baselines.jsx";
import { ResultRow } from "@/components/clinician/patient-detail/Results.jsx";
import { PlanHistory, PlanTable } from "@/components/clinician/patient-detail/Plan.jsx";
import { Notes } from "@/components/clinician/patient-detail/Notes.jsx";
import { UnwellReports } from "@/components/clinician/patient-detail/UnwellReports.jsx";
import { AdherenceChart, DayTable } from "@/components/clinician/patient-detail/Adherence.jsx";
import { BirthYear } from "@/components/clinician/patient-detail/BirthYear.jsx";

const DAYS = 28;

export default function PatientDetail() {
  const auth = useAuth();
  const { patientId } = useParams();
  const location = useLocation();
  const state = useLoad((signal) => getPatientDetail(patientId, DAYS, { signal }), [patientId]);
  const { setData, refresh: load } = state;

  if (state.status === "error" && state.error?.status === 404) {
    return (
      <div className="text-base">
        <PageTitle audience="clinician">Patient not found</PageTitle>
        <p className="mt-2 text-ink-soft">This patient isn’t on your list.</p>
        <Link to="/clinician/patients" className="mt-4 inline-block font-bold text-mint">
          All patients
        </Link>
      </div>
    );
  }
  if (state.status !== "ready") return <LoadState status={state.status} what="this patient" onRetry={state.reload} />;

  const {
    patient,
    reasons,
    unacknowledgedUnwell,
    emergencyContact,
    plan,
    progress,
    recentResults,
    unwellReports,
    notes = [],
    planHistory = [],
    baselines = [],
    myAccess = "full",
    mainClinician = null,
  } = state.data;
  // What the viewer may do (the server checks it too): full, view (read and add notes), or a head of the
  // clinic not on the care team (read only, until they join it).
  const can = { edit: myAccess === "full", note: myAccess !== "head", hand: mainClinician?.id === auth.user.id };
  const head = auth.user.clinic?.myRole === "head";
  const noteAdded = (note) => setData((data) => ({ ...data, notes: [note, ...(data.notes ?? [])] }));
  const yearSaved = (year) => setData((data) => ({ ...data, patient: { ...data.patient, ...year } }));

  // A baseline approved here (done together in clinic) updates the page in place.
  const introduced = (baseline) =>
    setData((data) => {
      const list = data.baselines.map((b) =>
        b.exerciseId === baseline.exerciseId ? { ...b, status: "approved", baseline } : b,
      );
      const today = new Set(data.plan.current.map((i) => i.exerciseId));
      const stillLocked = list.some((b) => b.status === "needed" && today.has(b.exerciseId));
      return {
        ...data,
        baselines: list,
        reasons: stillLocked ? data.reasons : data.reasons.filter((r) => r !== "needs_baseline"),
      };
    });

  // An acknowledgement updates this page in place (and the flag clears once none are left).
  const acknowledged = ({ report, unacknowledgedUnwell: left }) =>
    setData((data) => {
      const reports = data.unwellReports.map((r) => (r.id === report.id ? report : r));
      const otherReasons = data.reasons.filter((r) => !["unwell", "possible_fall"].includes(r));
      const reason = reports.some((r) => !r.acknowledgedAt && r.details?.kind === "suspected_fall")
        ? "possible_fall"
        : "unwell";
      return {
        ...data,
        unwellReports: reports,
        unacknowledgedUnwell: left,
        reasons: left ? [reason, ...otherReasons] : otherReasons,
      };
    });
  // Introducing an exercise in clinic is something to do now when it blocks today's plan; otherwise it is a record.
  const baselineNeeded = baselines.some((b) => b.status === "needed");
  const baselineSection = baselines.length > 0 && (
    <Baselines
      patientId={patient.id}
      firstName={patient.firstName}
      baselines={baselines}
      onApproved={introduced}
      canEdit={can.edit}
    />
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
              <PageTitle audience="clinician" className="leading-tight">
                {patient.firstName}
              </PageTitle>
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
        <UnwellReports
          patientId={patient.id}
          reports={unwellReports}
          onAcknowledged={acknowledged}
          canAcknowledge={can.edit}
        />
      )}

      {baselineNeeded && <Card>{baselineSection}</Card>}

      <AtAGlance progress={progress} recentResults={recentResults} />

      <Card>
        <CareTeam patientId={patient.id} firstName={patient.firstName} head={head} onChanged={load} />
      </Card>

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
              <div
                tabIndex={0}
                aria-label="Recent exercises, scrollable"
                className={`-mx-5 max-h-[28rem] min-h-0 flex-1 overflow-auto px-5 xl:max-h-none ${SCROLL_FOCUS}`}
              >
                <table className="w-full min-w-[40rem] border-collapse text-left">
                  <thead className="sticky top-0 z-10 bg-white">
                    <tr className={HEAD_ROW}>
                      {["When", "Exercise", "Done", "How it felt", "Counted by"].map((label) => (
                        <Th key={label} scope="col">
                          {label}
                        </Th>
                      ))}
                      <Th scope="col">
                        <span className="sr-only">Session</span>
                      </Th>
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

        <aside
          aria-label="Plan and notes"
          className="flex min-w-0 flex-col gap-6 xl:row-span-2 xl:grid xl:grid-rows-subgrid"
        >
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
                <SmallButton variant="primary" disabled>
                  Change plan
                </SmallButton>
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

          <Notes
            patientId={patient.id}
            firstName={patient.firstName}
            notes={notes}
            onAdded={noteAdded}
            canAdd={can.note}
          />
        </aside>
      </div>

      {/* Full width, below the plan and notes: one exercise per row, so the charts and tables have room. */}
      <Card>
        <ExerciseTrends patientId={patient.id} />
      </Card>

      <Card as="details" className="group p-0">
        <summary className="flex min-h-12 cursor-pointer list-none items-center gap-3 px-5 py-3 text-lg font-bold [&::-webkit-details-marker]:hidden">
          <span aria-hidden="true" className="inline-block text-ink-soft transition-transform group-open:rotate-90">
            ▸
          </span>
          Records: first session in clinic, programme and access history
        </summary>
        <div className="flex flex-col gap-8 border-t border-ink/15 p-5">
          {!baselineNeeded && baselineSection}
          <Programme
            patient={patient}
            canEdit={can.edit}
            canHandOver={can.hand}
            onChanged={(status) =>
              setData((data) => ({
                ...data,
                patient: { ...data.patient, ...status },
                reasons: status.status === "active" ? data.reasons : data.unacknowledgedUnwell ? ["unwell"] : [],
              }))
            }
          />
          <AccessHistory patientId={patient.id} />
        </div>
      </Card>
    </div>
  );
}

/** Who to call, at the top of the page (most needed when an unwell report is open). */
function EmergencyContact({ contact }) {
  return (
    <section
      aria-labelledby="contact-heading"
      className="flex flex-col gap-0.5 rounded-lg border border-ink/15 bg-white/70 px-4 py-3"
    >
      <h2 id="contact-heading" className="text-sm font-bold text-ink-soft">
        Emergency contact
      </h2>
      {contact ? (
        <p>
          {contact.name}
          {contact.relationship && ` (${contact.relationship})`} ·{" "}
          <a
            href={`tel:${contact.phone.replace(/[^\d+]/g, "")}`}
            className="tabular whitespace-nowrap font-bold text-mint"
          >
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
  const felt = recentResults
    .slice(0, 5)
    .map((r) => r.feeling)
    .filter(Boolean);
  const count = (f) => felt.filter((x) => x === f).length;
  const tiles = [
    [
      "This week",
      planned ? `${done} of ${planned}` : "Nothing planned",
      planned ? `${percent(done / planned)} done, last 7 days` : "last 7 days",
    ],
    [
      `Last ${DAYS} days`,
      percent(progress.totals.adherence),
      `${progress.totals.done} of ${progress.totals.planned} done`,
    ],
    [
      "Last exercise",
      ago(progress.lastActivityAt),
      progress.lastActivityAt ? formatDateTime(progress.lastActivityAt) : "Nothing saved yet",
    ],
    [
      "How it felt",
      felt.length ? `${count("hard")} hard` : "—",
      felt.length
        ? `of the last ${felt.length}: ${count("easy")} easy, ${count("just_right")} just right`
        : "No answers yet",
    ],
  ];
  return (
    <section aria-label="At a glance">
      <dl className="grid overflow-hidden rounded-xl border border-ink/15 bg-white/70 sm:grid-cols-2 xl:grid-cols-4">
        {tiles.map(([label, value, detail]) => (
          <div
            key={label}
            className="flex flex-col gap-0.5 border-ink/15 px-5 py-4 [&:not(:first-child)]:border-t sm:[&:nth-child(2)]:border-t-0 sm:[&:nth-child(even)]:border-l xl:[&:not(:first-child)]:border-t-0 xl:[&:not(:first-child)]:border-l"
          >
            <dt className="text-sm font-bold text-ink-soft">{label}</dt>
            <dd className="tabular text-2xl font-bold leading-tight">{value}</dd>
            <dd className="text-sm text-ink-soft">{detail}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
