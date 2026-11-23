import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { getPatientDetail, savePlan } from "../../api/index.js";
import { EXERCISES, describeTarget, getExercise } from "../../data/exercises.js";
import { LoadState, SmallButton, formatDay } from "../../components/clinician/common.jsx";

// Only exercises the backend accepts today (reps or holds). Walking needs a steps target first.
const CHOICES = Object.values(EXERCISES).filter((e) => e.kind === "reps" || e.kind === "hold");
const unit = (exercise) => (exercise?.kind === "hold" ? "seconds" : "times");
const LIMITS = { reps: 1000, hold: 3600 };
let nextKey = 1;

const fromItem = (item) => ({
  key: nextKey++,
  exerciseId: item.exerciseId,
  amount: String(item.target.reps ?? item.target.seconds ?? ""),
  minutes: String(item.minutes),
});

export default function PlanEditor() {
  const { patientId } = useParams();
  const navigate = useNavigate();
  const [state, setState] = useState({ status: "loading", data: null });
  const [rows, setRows] = useState([]);
  const [start, setStart] = useState("");
  const [errors, setErrors] = useState({});
  const [saving, setSaving] = useState(false);
  const errorRef = useRef(null);

  const load = useCallback(() => {
    setState({ status: "loading", data: null });
    getPatientDetail(patientId, 7)
      .then((data) => {
        setState({ status: "ready", data });
        setRows(data.plan.current.map(fromItem));
        setStart(data.plan.today);
      })
      .catch(() => setState({ status: "error", data: null }));
  }, [patientId]);
  useEffect(load, [load]);

  if (state.status !== "ready") return <LoadState status={state.status} what="the plan" onRetry={load} />;
  const { patient, plan } = state.data;

  const update = (key, change) => setRows((all) => all.map((r) => (r.key === key ? { ...r, ...change } : r)));
  const move = (index, by) =>
    setRows((all) => {
      const next = [...all];
      const [row] = next.splice(index, 1);
      next.splice(index + by, 0, row);
      return next;
    });
  const remove = (key) => setRows((all) => all.filter((r) => r.key !== key));
  const add = () => setRows((all) => [...all, { key: nextKey++, exerciseId: CHOICES[0].id, amount: "", minutes: "2" }]);

  function validate() {
    const found = {};
    rows.forEach((row) => {
      const exercise = getExercise(row.exerciseId);
      const amount = Number(row.amount);
      const minutes = Number(row.minutes);
      const max = LIMITS[exercise.kind];
      if (!Number.isInteger(amount) || amount < 1 || amount > max) found[`${row.key}-amount`] = `Enter 1 to ${max} ${unit(exercise)}.`;
      if (!Number.isInteger(minutes) || minutes < 1 || minutes > 60) found[`${row.key}-minutes`] = "Enter 1 to 60 minutes.";
    });
    if (!start || start < plan.today) found.start = `Pick ${formatDay(plan.today)} or later.`;
    return found;
  }

  async function save(event) {
    event.preventDefault();
    const found = validate();
    setErrors(found);
    if (Object.keys(found).length) {
      setTimeout(() => errorRef.current?.focus(), 0);
      return;
    }
    setSaving(true);
    try {
      await savePlan(patientId, {
        startDate: start,
        items: rows.map((row) => {
          const exercise = getExercise(row.exerciseId);
          const value = Number(row.amount);
          return { exerciseId: row.exerciseId, target: exercise.kind === "hold" ? { seconds: value } : { reps: value }, minutes: Number(row.minutes) };
        }),
      });
      const when = start === plan.today ? "today" : formatDay(start);
      navigate(`/clinician/patients/${patientId}`, { state: { notice: `Plan saved. It starts ${when}.` } });
    } catch (error) {
      setErrors({ form: error.message || "Couldn’t save the plan. Try again." });
      setSaving(false);
    }
  }

  const errorCount = Object.keys(errors).length;
  return (
    <form onSubmit={save} noValidate className="flex max-w-5xl flex-col gap-6 text-base">
      <div>
        <Link to={`/clinician/patients/${patientId}`} className="font-bold text-mint">
          ← {patient.firstName}
        </Link>
        <h1 className="mt-3 text-[2rem] font-bold tracking-[-0.01em]">Change {patient.firstName}’s plan</h1>
        <p className="mt-1 text-ink-soft">
          Past days never change. Starting today, anything {patient.firstName} already did today still counts.
        </p>
      </div>

      {errorCount > 0 && (
        <div ref={errorRef} tabIndex={-1} role="alert" className="rounded-control border-2 border-ink p-4 font-bold outline-none">
          {errors.form ?? `Fix ${errorCount === 1 ? "1 thing" : `${errorCount} things`} below before saving.`}
        </div>
      )}

      <label className="flex w-fit flex-col gap-1 font-bold">
        Starts on
        <input
          type="date"
          min={plan.today}
          value={start}
          onChange={(event) => setStart(event.target.value)}
          aria-invalid={errors.start ? true : undefined}
          aria-describedby={errors.start ? "start-error" : undefined}
          className="min-h-11 rounded-control border-2 border-ink bg-ground px-3 font-normal"
        />
        {errors.start && <span id="start-error" className="font-normal">{errors.start}</span>}
      </label>

      <fieldset className="flex flex-col gap-3">
        <legend className="mb-2 text-xl font-bold">Exercises, in order</legend>
        {rows.length === 0 && <p className="text-ink-soft">No exercises: {patient.firstName} will see a rest day.</p>}
        <ol className="flex flex-col gap-3">
          {rows.map((row, index) => {
            const exercise = getExercise(row.exerciseId);
            const name = exercise?.name ?? row.exerciseId;
            const amountError = errors[`${row.key}-amount`];
            const minutesError = errors[`${row.key}-minutes`];
            return (
              <li key={row.key} className="flex flex-wrap items-end gap-3 rounded-control border-2 border-ink/20 p-3">
                <span className="tabular min-w-6 pb-3 font-bold">{index + 1}.</span>
                <label className="flex flex-col gap-1 font-bold">
                  Exercise
                  <select
                    value={row.exerciseId}
                    onChange={(event) => update(row.key, { exerciseId: event.target.value })}
                    className="min-h-11 rounded-control border-2 border-ink bg-ground px-2 font-normal"
                  >
                    {CHOICES.map((choice) => (
                      <option key={choice.id} value={choice.id}>{choice.name}</option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1 font-bold">
                  Target ({unit(exercise)}{exercise?.perSide ? " each side" : ""})
                  <input
                    type="number"
                    inputMode="numeric"
                    min="1"
                    value={row.amount}
                    onChange={(event) => update(row.key, { amount: event.target.value })}
                    aria-invalid={amountError ? true : undefined}
                    aria-describedby={amountError ? `${row.key}-amount-error` : undefined}
                    className="tabular min-h-11 w-28 rounded-control border-2 border-ink bg-ground px-2 font-normal"
                  />
                </label>
                <label className="flex flex-col gap-1 font-bold">
                  Minutes
                  <input
                    type="number"
                    inputMode="numeric"
                    min="1"
                    max="60"
                    value={row.minutes}
                    onChange={(event) => update(row.key, { minutes: event.target.value })}
                    aria-invalid={minutesError ? true : undefined}
                    aria-describedby={minutesError ? `${row.key}-minutes-error` : undefined}
                    className="tabular min-h-11 w-24 rounded-control border-2 border-ink bg-ground px-2 font-normal"
                  />
                </label>
                <div className="flex flex-wrap gap-2">
                  <SmallButton onClick={() => move(index, -1)} disabled={index === 0} aria-label={`Move ${name} up`}>Up</SmallButton>
                  <SmallButton onClick={() => move(index, 1)} disabled={index === rows.length - 1} aria-label={`Move ${name} down`}>Down</SmallButton>
                  <SmallButton onClick={() => remove(row.key)} aria-label={`Remove ${name}`}>Remove</SmallButton>
                </div>
                {(amountError || minutesError) && (
                  <p className="basis-full font-bold">
                    {amountError && <span id={`${row.key}-amount-error`} className="block">{name}: {amountError}</span>}
                    {minutesError && <span id={`${row.key}-minutes-error`} className="block">{name}: {minutesError}</span>}
                  </p>
                )}
              </li>
            );
          })}
        </ol>
        <SmallButton onClick={add} className="self-start" disabled={rows.length >= 12}>
          Add an exercise
        </SmallButton>
      </fieldset>

      <section aria-labelledby="preview-heading" className="rounded-control bg-ground-deep p-4">
        <h2 id="preview-heading" className="font-bold">What {patient.firstName} will see on Today</h2>
        {rows.length === 0 ? (
          <p className="mt-1">“No exercises today. Rest is part of your plan.”</p>
        ) : (
          <ol className="mt-1 list-decimal pl-6">
            {rows.map((row) => {
              const exercise = getExercise(row.exerciseId);
              const value = Number(row.amount);
              const target = exercise.kind === "hold" ? { seconds: value || "?" } : { reps: value || "?" };
              return (
                <li key={row.key}>
                  {exercise.name} · {describeTarget(exercise, target)} · about {row.minutes || "?"} minutes
                </li>
              );
            })}
          </ol>
        )}
      </section>

      <div className="flex flex-wrap gap-3">
        <SmallButton type="submit" variant="primary" disabled={saving}>
          {saving ? "Saving…" : "Save plan"}
        </SmallButton>
        <Link to={`/clinician/patients/${patientId}`} className="inline-flex min-h-11 items-center px-2 font-bold text-mint">
          Cancel
        </Link>
      </div>
    </form>
  );
}
