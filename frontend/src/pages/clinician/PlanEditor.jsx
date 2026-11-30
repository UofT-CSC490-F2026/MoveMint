import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { getPatientDetail, savePlan } from "../../api/index.js";
import { EXERCISES, getExercise } from "../../data/exercises.js";
import { LoadState, SmallButton, formatDay } from "../../components/clinician/common.jsx";
import { DAYS, DAY_NAMES, DEFAULT_REST_SECONDS, LOAD_SUGGESTIONS, MAX_REST_SECONDS, MAX_SETS, POSITION_WORDS,
  describeDays, describePrescription, withDefaults } from "../../lib/prescription.js";

// Only exercises the backend accepts today (reps or holds). Walking needs a steps target first.
const CHOICES = Object.values(EXERCISES).filter((e) => e.catalog !== false && (e.kind === "reps" || e.kind === "hold"));
const unit = (exercise) => (exercise?.kind === "hold" ? "seconds" : "times");
const LIMITS = { reps: 1000, hold: 3600 };
let nextKey = 1;

const LOAD_MAX = 60;
const INPUT = "min-h-11 rounded-control border-2 border-ink bg-ground px-2 font-normal";

// A row of the form: everything as typed (strings), turned into a plan item on save.
const fromItem = (raw) => {
  const item = withDefaults(raw);
  return {
    key: nextKey++,
    exerciseId: item.exerciseId,
    amount: String(item.target.reps ?? item.target.seconds ?? ""),
    minutes: String(item.minutes),
    sets: String(item.sets),
    side: item.side ?? "",
    position: item.position ?? "",
    loadText: item.load?.description ?? "",
    loadKg: item.load?.kg ? String(item.load.kg) : "",
    rest: item.restSeconds === null ? "" : String(item.restSeconds),
    days: item.daysOfWeek ?? [...DAYS],
  };
};
const newRow = (exerciseId) => ({ ...fromItem({ exerciseId, target: {}, minutes: 2 }), amount: "" });

/** Keep only what the newly chosen exercise allows (side, position, load). */
function fitTo(row, exerciseId) {
  const exercise = getExercise(exerciseId);
  return {
    ...row,
    exerciseId,
    side: exercise.perSide ? row.side : "",
    position: exercise.positions.includes(row.position) ? row.position : "",
    loadText: exercise.loads ? row.loadText : "",
    loadKg: exercise.loads ? row.loadKg : "",
  };
}

/** The plan item the backend takes, from a row of the form. */
function toItem(row) {
  const exercise = getExercise(row.exerciseId);
  const value = Number(row.amount);
  const sets = Number(row.sets) || 1;
  const loadText = row.loadText.trim().replace(/\s+/g, " ");
  return {
    exerciseId: row.exerciseId,
    target: exercise.kind === "hold" ? { seconds: value } : { reps: value },
    minutes: Number(row.minutes),
    sets,
    side: row.side || null,
    position: row.position || null,
    load: loadText ? { description: loadText, ...(row.loadKg ? { kg: Number(row.loadKg) } : {}) } : null,
    restSeconds: sets > 1 && row.rest !== "" ? Number(row.rest) : null,
    daysOfWeek: row.days.length === 7 ? null : DAYS.filter((day) => row.days.includes(day)),
  };
}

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
        // An exercise no longer in exercises/*.json can't be saved again, so it's left out (and named).
        setRows(data.plan.current.filter((item) => getExercise(item.exerciseId)).map(fromItem));
        setStart(data.plan.today);
      })
      .catch(() => setState({ status: "error", data: null }));
  }, [patientId]);
  useEffect(load, [load]);

  if (state.status !== "ready") return <LoadState status={state.status} what="the plan" onRetry={load} />;
  const { patient, plan } = state.data;
  const retired = [...new Set(plan.current.filter((item) => !getExercise(item.exerciseId)).map((item) => item.exerciseId))];

  const update = (key, change) => setRows((all) => all.map((r) => (r.key === key ? { ...r, ...change } : r)));
  const choose = (key, exerciseId) => setRows((all) => all.map((r) => (r.key === key ? fitTo(r, exerciseId) : r)));
  const toggleDay = (key, day) =>
    setRows((all) => all.map((r) => (r.key !== key ? r
      : { ...r, days: r.days.includes(day) ? r.days.filter((d) => d !== day) : [...r.days, day] })));
  const move = (index, by) =>
    setRows((all) => {
      const next = [...all];
      const [row] = next.splice(index, 1);
      next.splice(index + by, 0, row);
      return next;
    });
  const remove = (key) => setRows((all) => all.filter((r) => r.key !== key));
  const add = () => setRows((all) => [...all, newRow(CHOICES[0].id)]);

  function validate() {
    const found = {};
    rows.forEach((row) => {
      const exercise = getExercise(row.exerciseId);
      const amount = Number(row.amount);
      const minutes = Number(row.minutes);
      const max = LIMITS[exercise.kind];
      if (!Number.isInteger(amount) || amount < 1 || amount > max) found[`${row.key}-amount`] = `Enter 1 to ${max} ${unit(exercise)}.`;
      if (!Number.isInteger(minutes) || minutes < 1 || minutes > 60) found[`${row.key}-minutes`] = "Enter 1 to 60 minutes.";
      const sets = Number(row.sets);
      if (!Number.isInteger(sets) || sets < 1 || sets > MAX_SETS) found[`${row.key}-sets`] = `Enter 1 to ${MAX_SETS} sets.`;
      const rest = Number(row.rest);
      if (sets > 1 && row.rest !== "" && (!Number.isInteger(rest) || rest < 0 || rest > MAX_REST_SECONDS)) {
        found[`${row.key}-rest`] = `Enter 0 to ${MAX_REST_SECONDS} seconds of rest, or leave it empty.`;
      }
      if (row.loadText.trim().length > LOAD_MAX) found[`${row.key}-load`] = `Describe the load in ${LOAD_MAX} characters or fewer.`;
      const kg = Number(row.loadKg);
      if (row.loadKg !== "" && (!row.loadText.trim() || !(kg > 0) || kg > 50)) {
        found[`${row.key}-load`] = row.loadText.trim() ? "Enter a weight from 0.1 to 50 kg, or leave it empty." : "Say what to use before its weight.";
      }
      if (row.days.length === 0) found[`${row.key}-days`] = "Choose at least one day.";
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
        items: rows.map(toItem),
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
      <datalist id="load-suggestions">
        {LOAD_SUGGESTIONS.map((suggestion) => <option key={suggestion} value={suggestion} />)}
      </datalist>
      <div>
        <Link to={`/clinician/patients/${patientId}`} className="font-bold text-mint">
          ← {patient.firstName}
        </Link>
        <h1 className="mt-3 text-[2rem] font-bold tracking-[-0.01em]">Change {patient.firstName}’s plan</h1>
        <p className="mt-1 text-ink-soft">
          Past days never change. Starting today, anything {patient.firstName} already did today still counts.
        </p>
      </div>

      {retired.length > 0 && (
        <p role="note" className="rounded-control border-2 border-ink p-4">
          No longer offered, so left out of this plan: {retired.join(", ")}. Saving the plan removes{" "}
          {retired.length === 1 ? "it" : "them"} for {patient.firstName}.
        </p>
      )}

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
          {rows.map((row, index) => (
            <PlanRow
              key={row.key}
              row={row}
              index={index}
              count={rows.length}
              errors={errors}
              onChange={(change) => update(row.key, change)}
              onChoose={(exerciseId) => choose(row.key, exerciseId)}
              onToggleDay={(day) => toggleDay(row.key, day)}
              onMove={(by) => move(index, by)}
              onRemove={() => remove(row.key)}
            />
          ))}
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
              const item = toItem(row);
              const value = Number(row.amount) || "?";
              const shown = { ...item, sets: item.sets || 1, target: exercise.kind === "hold" ? { seconds: value } : { reps: value } };
              return (
                <li key={row.key}>
                  {[exercise.name, ...describePrescription(exercise, shown), `about ${row.minutes || "?"} minutes`].join(" · ")}
                  {item.daysOfWeek && <> ({describeDays(item.daysOfWeek)} only)</>}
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

const ERROR_KEYS = ["amount", "minutes", "sets", "rest", "load", "days"];

/**
 * One exercise in the plan: what, how much and how long on the first line; then sets, side,
 * position, load, rest and days. Only the choices the exercise allows are offered (exercises/*.json).
 */
function PlanRow({ row, index, count, errors, onChange, onChoose, onToggleDay, onMove, onRemove }) {
  const exercise = getExercise(row.exerciseId);
  const name = exercise?.name ?? row.exerciseId;
  const id = (field) => `${row.key}-${field}`;
  const error = (field) => errors[id(field)];
  const described = (field) => ({
    "aria-invalid": error(field) ? true : undefined,
    "aria-describedby": error(field) ? `${id(field)}-error` : undefined,
  });
  const sets = Number(row.sets) || 1;
  const rowErrors = ERROR_KEYS.filter((field) => error(field));

  return (
    <li className="flex flex-col gap-3 rounded-control border-2 border-ink/20 p-3">
      <div className="flex flex-wrap items-end gap-3">
        <span className="tabular min-w-6 pb-3 font-bold">{index + 1}.</span>
        <label className="flex flex-col gap-1 font-bold">
          Exercise
          <select value={row.exerciseId} onChange={(event) => onChoose(event.target.value)} className={INPUT}>
            {CHOICES.map((choice) => (
              <option key={choice.id} value={choice.id}>{choice.name}</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 font-bold">
          Target ({unit(exercise)}{exercise?.perSide && !row.side ? " each side" : ""}{sets > 1 ? " per set" : ""})
          <input type="number" inputMode="numeric" min="1" value={row.amount}
            onChange={(event) => onChange({ amount: event.target.value })} {...described("amount")}
            className={`tabular w-28 ${INPUT}`} />
        </label>
        <label className="flex flex-col gap-1 font-bold">
          Sets
          <input type="number" inputMode="numeric" min="1" max={MAX_SETS} value={row.sets}
            onChange={(event) => onChange({ sets: event.target.value })} {...described("sets")}
            className={`tabular w-20 ${INPUT}`} />
        </label>
        <label className="flex flex-col gap-1 font-bold">
          Minutes
          <input type="number" inputMode="numeric" min="1" max="60" value={row.minutes}
            onChange={(event) => onChange({ minutes: event.target.value })} {...described("minutes")}
            className={`tabular w-24 ${INPUT}`} />
        </label>
        <div className="flex flex-wrap gap-2">
          <SmallButton onClick={() => onMove(-1)} disabled={index === 0} aria-label={`Move ${name} up`}>Up</SmallButton>
          <SmallButton onClick={() => onMove(1)} disabled={index === count - 1} aria-label={`Move ${name} down`}>Down</SmallButton>
          <SmallButton onClick={onRemove} aria-label={`Remove ${name}`}>Remove</SmallButton>
        </div>
      </div>

      <div className="flex flex-wrap items-end gap-3 pl-9">
        {exercise.perSide && (
          <label className="flex flex-col gap-1 font-bold">
            Side
            <select value={row.side} onChange={(event) => onChange({ side: event.target.value })} className={INPUT}>
              <option value="">Both sides</option>
              <option value="left">Left only</option>
              <option value="right">Right only</option>
            </select>
          </label>
        )}
        {exercise.positions.length > 0 && (
          <label className="flex flex-col gap-1 font-bold">
            Position
            <select value={row.position} onChange={(event) => onChange({ position: event.target.value })} className={INPUT}>
              <option value="">Not set</option>
              {exercise.positions.map((position) => (
                <option key={position} value={position}>{POSITION_WORDS[position]}</option>
              ))}
            </select>
          </label>
        )}
        {exercise.loads && (
          <>
            <label className="flex flex-col gap-1 font-bold">
              Use (optional)
              <input type="text" list="load-suggestions" maxLength={LOAD_MAX} value={row.loadText}
                placeholder="e.g. Red band" onChange={(event) => onChange({ loadText: event.target.value })}
                {...described("load")} className={`w-56 ${INPUT}`} />
            </label>
            <label className="flex flex-col gap-1 font-bold">
              kg (optional)
              <input type="number" inputMode="decimal" min="0.1" max="50" step="0.1" value={row.loadKg}
                onChange={(event) => onChange({ loadKg: event.target.value })} {...described("load")}
                className={`tabular w-24 ${INPUT}`} />
            </label>
          </>
        )}
        {sets > 1 && (
          <label className="flex flex-col gap-1 font-bold">
            Rest between sets (s)
            <input type="number" inputMode="numeric" min="0" max={MAX_REST_SECONDS} value={row.rest}
              placeholder={String(DEFAULT_REST_SECONDS)} onChange={(event) => onChange({ rest: event.target.value })}
              {...described("rest")} className={`tabular w-28 ${INPUT}`} />
          </label>
        )}
        <fieldset className="flex flex-col gap-1" aria-describedby={error("days") ? `${id("days")}-error` : undefined}>
          <legend className="font-bold">Days ({describeDays(row.days, { short: true })})</legend>
          <div className="flex flex-wrap gap-1">
            {DAYS.map((day) => (
              <label key={day} className="flex min-h-11 min-w-11 cursor-pointer items-center justify-center gap-1 rounded-control border-2 border-ink/30 px-2 has-[:checked]:border-mint has-[:checked]:bg-mint-pale has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ink">
                <input type="checkbox" checked={row.days.includes(day)} onChange={() => onToggleDay(day)}
                  aria-label={`${name} on ${DAY_NAMES[day]}s`} className="size-4 accent-mint" />
                <span aria-hidden="true">{DAY_NAMES[day].slice(0, 3)}</span>
              </label>
            ))}
          </div>
        </fieldset>
      </div>

      {rowErrors.length > 0 && (
        <p className="font-bold">
          {rowErrors.map((field) => (
            <span key={field} id={`${id(field)}-error`} className="block">{name}: {error(field)}</span>
          ))}
        </p>
      )}
    </li>
  );
}
