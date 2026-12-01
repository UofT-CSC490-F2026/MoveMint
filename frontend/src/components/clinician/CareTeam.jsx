import { useCallback, useEffect, useId, useState } from "react";
import { getCareTeam, listClinicMembers, setCareTeam } from "@/api/index.js";
import { SmallButton } from "@/components/clinician/common.jsx";
import ErrorText from "@/components/ui/ErrorText.jsx";

const ACCESS = { full: "Full access", view: "View only" };

/**
 * Who looks after the patient. Everyone on it (and heads) can see it; heads change it: who is on it, each
 * person's access, and the main clinician (who gets "I feel unwell" emails and always has full access).
 */
export default function CareTeam({ patientId, firstName, head, onChanged }) {
  const [team, setTeam] = useState(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(null); // the draft: [{ clinicianId, firstName, access, isMain }]
  const [members, setMembers] = useState([]); // the clinic, to add people from
  const [busy, setBusy] = useState(false);
  const addId = useId();

  const load = useCallback(() => {
    getCareTeam(patientId)
      .then(setTeam)
      .catch(() => setError("Couldn’t load the care team."));
  }, [patientId]);
  useEffect(load, [load]);

  async function startEditing() {
    setError("");
    try {
      setMembers(await listClinicMembers());
      setEditing(
        team.map(({ clinicianId, firstName: name, access, isMain }) => ({
          clinicianId,
          firstName: name,
          access,
          isMain,
        })),
      );
    } catch {
      setError("Couldn’t load the clinic’s members. Try again.");
    }
  }

  const update = (id, change) => setEditing((d) => d.map((m) => (m.clinicianId === id ? { ...m, ...change } : m)));
  const makeMain = (id) =>
    setEditing((d) =>
      d.map((m) => ({ ...m, isMain: m.clinicianId === id, access: m.clinicianId === id ? "full" : m.access })),
    );
  const add = (id) => {
    const person = members.find((m) => m.id === id);
    if (person)
      setEditing((d) => [...d, { clinicianId: id, firstName: person.firstName, access: "view", isMain: false }]);
  };

  async function save() {
    setBusy(true);
    setError("");
    try {
      setTeam(
        await setCareTeam(
          patientId,
          editing.map(({ clinicianId, access, isMain }) => ({ clinicianId, access, isMain })),
        ),
      );
      setEditing(null);
      onChanged?.();
    } catch (failure) {
      setError(failure.message || "Couldn’t save the care team. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="care-team-heading" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="care-team-heading" className="text-lg font-bold">
          Care team
        </h2>
        {head && team && !editing && <SmallButton onClick={startEditing}>Change care team</SmallButton>}
      </div>
      {!team && !error && (
        <p aria-busy="true" className="text-ink-soft">
          Loading…
        </p>
      )}
      {team && !editing && (
        <ul className="flex flex-col divide-y divide-ink/15 border-y border-ink/15">
          {team.map((m) => (
            <li key={m.clinicianId} className="flex flex-wrap items-center gap-x-3 py-2">
              <span className="font-bold">{m.firstName}</span>
              <span className="text-ink-soft">
                {m.isMain ? "Main clinician · gets the unwell emails" : ACCESS[m.access]}
              </span>
            </li>
          ))}
        </ul>
      )}
      {editing && (
        <div
          role="group"
          aria-label={`Change ${firstName}’s care team`}
          className="flex flex-col gap-3 rounded-control border-2 border-ink p-4"
        >
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-ink/25 text-sm text-ink-soft">
                <th scope="col" className="px-2 py-1">
                  Clinician
                </th>
                <th scope="col" className="px-2 py-1">
                  Main clinician
                </th>
                <th scope="col" className="px-2 py-1">
                  Access
                </th>
                <th scope="col" className="px-2 py-1">
                  <span className="sr-only">Remove</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {editing.map((m) => (
                <tr key={m.clinicianId} className="border-b border-ink/10">
                  <th scope="row" className="px-2 py-2 font-bold">
                    {m.firstName}
                  </th>
                  <td className="px-2 py-2">
                    <input
                      type="radio"
                      name="main-clinician"
                      checked={m.isMain}
                      onChange={() => makeMain(m.clinicianId)}
                      aria-label={`${m.firstName} is the main clinician`}
                      className="size-5"
                    />
                  </td>
                  <td className="px-2 py-2">
                    <select
                      value={m.access}
                      disabled={m.isMain}
                      onChange={(e) => update(m.clinicianId, { access: e.target.value })}
                      aria-label={`${m.firstName}’s access`}
                      className="min-h-11 rounded-control border-2 border-ink bg-ground px-2"
                    >
                      <option value="full">Full access</option>
                      <option value="view">View only</option>
                    </select>
                  </td>
                  <td className="px-2 py-2">
                    {!m.isMain && (
                      <SmallButton
                        onClick={() => setEditing((d) => d.filter((x) => x.clinicianId !== m.clinicianId))}
                        aria-label={`Take ${m.firstName} off the care team`}
                      >
                        Take off
                      </SmallButton>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {members.some((m) => !editing.some((e) => e.clinicianId === m.id)) && (
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor={addId} className="font-bold">
                Add someone
              </label>
              <select
                id={addId}
                value=""
                onChange={(e) => add(e.target.value)}
                className="min-h-11 rounded-control border-2 border-ink bg-ground px-2"
              >
                <option value="">Choose…</option>
                {members
                  .filter((m) => !editing.some((e) => e.clinicianId === m.id))
                  .map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.firstName}
                    </option>
                  ))}
              </select>
            </div>
          )}
          <p className="text-sm text-ink-soft">
            The main clinician gets {firstName}’s “I feel unwell” emails and always has full access. View only: they can
            read the record and add notes, but not change the plan or acknowledge reports.
          </p>
          <div className="flex flex-wrap gap-2">
            <SmallButton variant="primary" onClick={save} disabled={busy}>
              {busy ? "Saving…" : "Save care team"}
            </SmallButton>
            <SmallButton onClick={() => (setEditing(null), setError(""))} disabled={busy}>
              Cancel
            </SmallButton>
          </div>
        </div>
      )}
      {error && <ErrorText>{error}</ErrorText>}
    </section>
  );
}
