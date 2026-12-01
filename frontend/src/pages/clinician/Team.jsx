import { useEffect, useId, useRef, useState } from "react";
import {
  cancelClinicianInvite,
  changeMemberRole,
  inviteClinician,
  listClinicMembers,
  listClinicianInvites,
  listPatients,
  removeClinicMember,
  resendClinicianInvite,
} from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import { LoadState, SmallButton } from "@/components/clinician/common.jsx";
import { formatDate } from "@/lib/format.js";
import { useLoad } from "@/hooks/useLoad.js";
import { useAction } from "@/hooks/useAction.js";
import Card from "@/components/ui/Card.jsx";
import { Td, Th } from "@/components/ui/Table.jsx";
import PageTitle from "@/components/ui/PageTitle.jsx";
import ErrorText from "@/components/ui/ErrorText.jsx";

const ROLE = { head: "Head", clinician: "Clinician" };
const DELIVERY = {
  sent: "Sent",
  logged: "Written to the log (dev)",
  not_sent: "Not sent (email is off)",
  failed: "Couldn’t send",
};

/**
 * Heads only: who is in the clinic, the invitations still open, inviting someone new, changing roles and
 * removing someone. A clinic always keeps at least one head; removing someone first hands each of their
 * patients to a new main clinician.
 */
export default function Team() {
  const auth = useAuth();
  const state = useLoad(async (signal) => {
    const [members, invites] = await Promise.all([listClinicMembers({ signal }), listClinicianInvites({ signal })]);
    return { members, invites };
  }, []);
  const load = state.refresh; // after a change: quietly, keeping the page as it is if it fails
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState(null); // the member being removed

  if (state.status !== "ready") return <LoadState status={state.status} what="your team" onRetry={state.reload} />;
  const { members, invites } = state.data;
  const heads = members.filter((m) => m.role === "head").length;

  async function act(work, done) {
    setBusy(true);
    setMessage(null);
    try {
      setMessage(done(await work()));
      load();
    } catch (error) {
      setMessage(error.message || "That didn’t work. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const changeRole = (m) => {
    const role = m.role === "head" ? "clinician" : "head";
    act(
      () => changeMemberRole(m.id, role),
      () => `${m.firstName} is now ${role === "head" ? "a head" : "a clinician"}.`,
    );
  };

  return (
    <div className="flex flex-col gap-6 text-base">
      <header>
        <PageTitle audience="clinician">Team</PageTitle>
        <p className="mt-1 max-w-3xl text-ink-soft">
          Everyone in {auth.user.clinic?.name ?? "your clinic"}. Heads invite clinicians, change roles and choose each
          patient’s care team. Each clinician sees only the patients on their care teams.
        </p>
      </header>

      <p aria-live="polite" className="font-bold">
        {message}
      </p>

      <Card as="section" aria-labelledby="members-heading">
        <h2 id="members-heading" className="text-lg font-bold">
          Members ({members.length})
        </h2>
        <div className="-mx-5 mt-3 overflow-x-auto px-5">
          <table className="w-full min-w-[40rem] border-collapse text-left">
            <thead>
              <tr className="border-b border-ink/25">
                {["Name", "Role", "Main clinician for", "On care teams", "Joined", "Actions"].map((label) => (
                  <Th key={label} scope="col">
                    {label}
                  </Th>
                ))}
              </tr>
            </thead>
            <tbody>
              {members.map((m) => {
                const lastHead = m.role === "head" && heads === 1;
                const me = m.id === auth.user.id;
                return (
                  <tr key={m.id} className="border-b border-ink/10">
                    <Td as="th" scope="row" className="font-bold">
                      {m.firstName}
                      {me ? " (you)" : ""}
                    </Td>
                    <Td>{ROLE[m.role]}</Td>
                    <Td className="tabular">
                      {m.mainPatients} {m.mainPatients === 1 ? "patient" : "patients"}
                    </Td>
                    <Td className="tabular">{m.totalPatients}</Td>
                    <Td>{formatDate(m.joinedAt)}</Td>
                    <Td>
                      <div className="flex flex-wrap gap-2">
                        <SmallButton
                          onClick={() => changeRole(m)}
                          disabled={busy || lastHead}
                          aria-label={`${m.role === "head" ? "Make clinician" : "Make head"}: ${m.firstName}`}
                        >
                          {m.role === "head" ? "Make clinician" : "Make head"}
                        </SmallButton>
                        <SmallButton
                          onClick={() => setRemoving(m)}
                          disabled={busy || lastHead}
                          aria-label={`Remove ${m.firstName} from the clinic`}
                        >
                          Remove
                        </SmallButton>
                      </div>
                      {lastHead && (
                        <p className="mt-1 text-sm text-ink-soft">The only head. Make someone else a head first.</p>
                      )}
                    </Td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      {removing && (
        <RemoveDialog
          member={removing}
          members={members}
          onCancel={() => setRemoving(null)}
          onRemoved={(result) => {
            setRemoving(null);
            setMessage(
              `${removing.firstName} is no longer in the clinic.` +
                (result.patientsReassigned
                  ? ` ${result.patientsReassigned} ${result.patientsReassigned === 1 ? "patient has" : "patients have"} a new main clinician.`
                  : "") +
                (result.codesExpired
                  ? ` ${result.codesExpired} unused referral ${result.codesExpired === 1 ? "code" : "codes"} stopped working.`
                  : ""),
            );
            load();
          }}
        />
      )}

      <Card as="section" aria-labelledby="invites-heading">
        <h2 id="invites-heading" className="text-lg font-bold">
          Invitations
        </h2>
        <InviteClinician
          onSent={(invite) => (setMessage(`Invitation sent to ${invite.firstName} (${invite.email}).`), load())}
        />
        {invites.length === 0 ? (
          <p className="mt-4 text-ink-soft">No open invitations.</p>
        ) : (
          <div className="-mx-5 mt-4 overflow-x-auto px-5">
            <table className="w-full min-w-[40rem] border-collapse text-left">
              <thead>
                <tr className="border-b border-ink/25">
                  {["Name", "Email", "Role", "Sent", "Works until", "Actions"].map((label) => (
                    <Th key={label} scope="col">
                      {label}
                    </Th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {invites.map((i) => (
                  <tr key={i.id} className="border-b border-ink/10">
                    <Td as="th" scope="row" className="font-bold">
                      {i.firstName}
                    </Td>
                    <Td>{i.email ?? "—"}</Td>
                    <Td>{ROLE[i.role]}</Td>
                    <Td>
                      {formatDate(i.sentAt)}
                      <span className="block text-sm text-ink-soft">{DELIVERY[i.delivery] ?? ""}</span>
                    </Td>
                    <Td>
                      {i.status === "expired" ? (
                        <strong>Ran out {formatDate(i.expiresAt)}</strong>
                      ) : (
                        formatDate(i.expiresAt)
                      )}
                    </Td>
                    <Td>
                      <div className="flex flex-wrap gap-2">
                        {i.status === "open" && (
                          <SmallButton
                            disabled={busy}
                            aria-label={`Send the invitation to ${i.firstName} again`}
                            onClick={() =>
                              act(
                                () => resendClinicianInvite(i.id),
                                () => `Sent again to ${i.firstName}.`,
                              )
                            }
                          >
                            Resend
                          </SmallButton>
                        )}
                        <SmallButton
                          disabled={busy}
                          aria-label={`Cancel the invitation to ${i.firstName}`}
                          onClick={() =>
                            act(
                              () => cancelClinicianInvite(i.id),
                              () => `The invitation to ${i.firstName} is cancelled.`,
                            )
                          }
                        >
                          Cancel
                        </SmallButton>
                      </div>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

const NO_INVITE = { firstName: "", email: "", role: "clinician" };

function InviteClinician({ onSent }) {
  const [values, setValues] = useState(NO_INVITE);
  const [incomplete, setIncomplete] = useState(false);
  const send = useAction(inviteClinician);
  const busy = send.busy;
  const id = useId();
  const error = incomplete
    ? "Type their first name and work email."
    : send.error && (send.error.message || "Couldn’t send the invitation. Try again.");

  async function submit(event) {
    event.preventDefault();
    const missing = !values.firstName.trim() || !values.email.trim();
    setIncomplete(missing);
    if (missing) return;
    const sent = await send.run(values);
    if (!sent.ok) return;
    onSent(sent.value);
    setValues(NO_INVITE);
  }

  const field = "min-h-11 rounded-control border-2 border-ink bg-ground px-3 font-normal";
  return (
    <form onSubmit={submit} noValidate aria-label="Invite a clinician" className="mt-3 flex flex-wrap items-end gap-3">
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-name`} className="font-bold">
          First name
        </label>
        <input
          id={`${id}-name`}
          className={field}
          value={values.firstName}
          autoComplete="off"
          onChange={(e) => setValues((v) => ({ ...v, firstName: e.target.value }))}
        />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-email`} className="font-bold">
          Work email
        </label>
        <input
          id={`${id}-email`}
          className={field}
          type="email"
          value={values.email}
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => setValues((v) => ({ ...v, email: e.target.value }))}
        />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-role`} className="font-bold">
          Role
        </label>
        <select
          id={`${id}-role`}
          className={field}
          value={values.role}
          onChange={(e) => setValues((v) => ({ ...v, role: e.target.value }))}
        >
          <option value="clinician">Clinician</option>
          <option value="head">Head</option>
        </select>
      </div>
      <SmallButton type="submit" variant="primary" disabled={busy}>
        {busy ? "Sending…" : "Send invitation"}
      </SmallButton>
      {error && <ErrorText className="w-full">{error}</ErrorText>}
      <p className="w-full text-sm text-ink-soft">
        They sign in with this address to accept. The invitation works for 7 days.
      </p>
    </form>
  );
}

/** Removing someone: pick a new main clinician for each patient they're main clinician for first. */
function RemoveDialog({ member, members, onCancel, onRemoved }) {
  const [patients, setPatients] = useState(null); // their main patients: [{ id, firstName }]
  const [choice, setChoice] = useState({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const headingRef = useRef(null);
  const others = members.filter((m) => m.id !== member.id);

  useEffect(() => {
    headingRef.current?.focus();
    listPatients()
      .then(({ patients: all }) =>
        setPatients(all.filter((p) => p.mainClinicianId === member.id).map(({ id, firstName }) => ({ id, firstName }))),
      )
      .catch(() => setError("Couldn’t load their patients. Close this and try again."));
  }, [member.id]);

  const ready = patients !== null && patients.every((p) => choice[p.id]);

  async function remove() {
    setBusy(true);
    setError("");
    try {
      onRemoved(await removeClinicMember(member.id, choice));
    } catch (failure) {
      setError(failure.message || "Couldn’t remove them. Try again.");
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="remove-heading" role="region" className="rounded-xl border-2 border-ink bg-white p-5">
      <h2 id="remove-heading" ref={headingRef} tabIndex={-1} className="text-lg font-bold outline-none">
        Remove {member.firstName} from the clinic?
      </h2>
      <p className="mt-1 max-w-3xl text-ink-soft">
        They will no longer see any patients. Their unused referral codes and the invitations they sent stop working.
        Their notes and approvals keep their name.
      </p>
      {patients === null && !error && (
        <p className="mt-3" aria-busy="true">
          Loading their patients…
        </p>
      )}
      {patients?.length === 0 && <p className="mt-3">They aren’t the main clinician for anyone.</p>}
      {patients?.length > 0 && (
        <fieldset className="mt-4 flex flex-col gap-3">
          <legend className="font-bold">New main clinician for each of their patients</legend>
          {patients.map((p) => (
            <div key={p.id} className="flex flex-wrap items-center gap-3">
              <span aria-hidden="true" className="min-w-32 font-bold">
                {p.firstName}
              </span>
              <select
                value={choice[p.id] ?? ""}
                onChange={(e) => setChoice((c) => ({ ...c, [p.id]: e.target.value }))}
                aria-label={`New main clinician for ${p.firstName}`}
                className="min-h-11 rounded-control border-2 border-ink bg-ground px-2"
              >
                <option value="">Choose…</option>
                {others.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.firstName}
                  </option>
                ))}
              </select>
            </div>
          ))}
        </fieldset>
      )}
      {error && <ErrorText className="mt-3">{error}</ErrorText>}
      <div className="mt-4 flex flex-wrap gap-3">
        <SmallButton variant="primary" onClick={remove} disabled={busy || !ready}>
          {busy ? "Removing…" : `Remove ${member.firstName}`}
        </SmallButton>
        <SmallButton onClick={onCancel} disabled={busy}>
          Keep {member.firstName}
        </SmallButton>
      </div>
    </section>
  );
}
