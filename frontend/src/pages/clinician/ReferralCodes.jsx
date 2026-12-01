import { useEffect, useRef, useState } from "react";
import { createReferralCode, expireReferralCode, listReferralCodes, resendInvite } from "@/api/index.js";
import { LoadState, SmallButton } from "@/components/clinician/common.jsx";
import { formatDate } from "@/lib/format.js";
import { AlertIcon, CheckIcon } from "@/components/ui/Icons.jsx";
import { InviteForm, codeStatus, sentMessage, spaced } from "@/components/clinician/Invites.jsx";
import { useLoad } from "@/hooks/useLoad.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

export default function ReferralCodes() {
  const state = useLoad((signal) => listReferralCodes({ signal }), []);
  const { setData: setCodes } = state;
  const [days, setDays] = useState("14");
  const [busy, setBusy] = useState(false);
  const [handout, setHandout] = useState(null); // the code shown as a printable handout
  const [inviting, setInviting] = useState(null); // the invite form: { firstName } to start from, or null
  const [confirming, setConfirming] = useState(null);
  const [message, setMessage] = useState(null);
  const handoutRef = useRef(null);

  useEffect(() => {
    if (handout) handoutRef.current?.focus();
  }, [handout]);

  const replaceCode = (updated) => setCodes((codes) => codes.map((c) => (c.code === updated.code ? updated : c)));

  async function create() {
    setBusy(true);
    setMessage(null);
    try {
      const code = await createReferralCode(Number(days));
      setCodes((codes) => [code, ...(codes ?? [])]);
      setHandout(code);
    } catch {
      setMessage("Couldn’t create a code. Try again.");
    } finally {
      setBusy(false);
    }
  }

  function invited(code) {
    setCodes((codes) => [code, ...(codes ?? [])]);
    setInviting(null);
    setHandout(null);
    setMessage(sentMessage(code));
  }

  async function resend(code) {
    setBusy(true);
    try {
      const updated = await resendInvite(code);
      replaceCode(updated);
      setMessage(sentMessage(updated, true));
    } catch (error) {
      setMessage(error.message || "Couldn’t send it again.");
    } finally {
      setBusy(false);
    }
  }

  async function expire(c) {
    setBusy(true);
    try {
      const updated = await expireReferralCode(c.code);
      replaceCode(updated);
      setMessage(
        c.invite
          ? `The invitation to ${c.invite.first_name} is cancelled. ${spaced(c.code)} no longer works.`
          : `${spaced(c.code)} no longer works.`,
      );
      if (handout?.code === c.code) setHandout(null);
    } catch (error) {
      setMessage(error.message || "Couldn’t expire the code.");
    } finally {
      setBusy(false);
      setConfirming(null);
    }
  }

  const copy = async (code) => {
    try {
      await navigator.clipboard.writeText(code);
      setMessage(`Copied ${spaced(code)}.`);
    } catch {
      setMessage(`Couldn’t copy. The code is ${spaced(code)}.`);
    }
  };

  return (
    <div className="flex flex-col gap-6 text-base">
      <header className="print:hidden">
        <PageTitle audience="clinician">Referral codes</PageTitle>
        <p className="mt-1 max-w-3xl text-ink-soft">
          A patient signs up with one of your codes, then appears on your Patients list. Each code works once. Print it
          as a handout, or email it as an invitation: the link in the email fills in the code for them.
        </p>
      </header>

      <div className="flex flex-wrap items-end gap-3 print:hidden">
        <label className="flex flex-col gap-1 font-bold">
          Code works for
          <select
            value={days}
            onChange={(event) => setDays(event.target.value)}
            className="min-h-11 rounded-control border-2 border-ink bg-ground px-2 font-normal"
          >
            {[7, 14, 30, 60, 90].map((n) => (
              <option key={n} value={n}>
                {n} days
              </option>
            ))}
          </select>
        </label>
        <SmallButton variant="primary" onClick={create} disabled={busy}>
          {busy ? "Working…" : "Create a code"}
        </SmallButton>
        <SmallButton onClick={() => setInviting({ firstName: "" })} disabled={busy} aria-expanded={Boolean(inviting)}>
          Invite by email
        </SmallButton>
      </div>

      {inviting && (
        <InviteForm
          key={inviting.firstName}
          startName={inviting.firstName}
          days={Number(days)}
          onSent={invited}
          onCancel={() => setInviting(null)}
        />
      )}

      <p aria-live="polite" className="font-bold print:hidden">
        {message}
      </p>

      {handout && (
        <section
          ref={handoutRef}
          tabIndex={-1}
          aria-labelledby="handout-heading"
          className="max-w-3xl rounded-control border-4 border-mint p-6 outline-none print:max-w-none print:border-0 print:p-0"
        >
          <h2 id="handout-heading" className="text-heading font-bold">
            Your MoveMint code
          </h2>
          <p className="tabular mt-2 text-[3.5rem] font-bold tracking-[0.15em] text-mint">{spaced(handout.code)}</p>
          <p className="text-xl">Use it by {formatDate(handout.expires_at)}.</p>
          <ol className="mt-4 flex list-decimal flex-col gap-2 pl-8 text-xl">
            <li>Open MoveMint on your computer or tablet.</li>
            <li>Choose “I have a code”.</li>
            <li>Type the code above. Capital letters and spaces don’t matter.</li>
            <li>Type your email. We will email you a code to type in. A family member can help.</li>
          </ol>
          {handout.invite && <p className="mt-4 text-xl">Use the email address your invitation was sent to.</p>}
          <div className="mt-6 flex flex-wrap gap-3 print:hidden">
            <SmallButton onClick={() => copy(handout.code)}>Copy code</SmallButton>
            <SmallButton onClick={() => window.print()}>Print handout</SmallButton>
            <SmallButton onClick={() => setHandout(null)}>Close</SmallButton>
          </div>
        </section>
      )}

      <section aria-labelledby="codes-heading" className={`flex flex-col gap-3 ${handout ? "print:hidden" : ""}`}>
        <h2 id="codes-heading" className="text-xl font-bold">
          Your codes
        </h2>
        {state.status !== "ready" ? (
          <LoadState status={state.status} what="your codes" onRetry={state.reload} />
        ) : state.data.length === 0 ? (
          <p className="text-ink-soft">No codes yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[52rem] border-collapse text-left">
              <thead>
                <tr className="border-b-2 border-ink">
                  {["Code", "Sent to", "Status", "Works until", "Used by", ""].map((label, i) => (
                    <th key={label || i} scope="col" className="px-3 py-2 font-bold">
                      {label || <span className="sr-only">Actions</span>}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {state.data.map((c) => (
                  <tr key={c.code} className="border-b border-ink/15 align-middle">
                    <th
                      scope="row"
                      className="tabular whitespace-nowrap px-3 py-2 font-bold tracking-[0.08em]"
                      title={`Created ${formatDate(c.created_at)}`}
                    >
                      {spaced(c.code)}
                    </th>
                    <td className="px-3 py-2">
                      {c.invite ? (
                        <>
                          <span className="font-bold">{c.invite.first_name}</span>
                          {c.invite.email && (
                            <span className="block whitespace-nowrap text-ink-soft">{c.invite.email}</span>
                          )}
                        </>
                      ) : (
                        <span className="text-ink-soft">Printed or copied</span>
                      )}
                    </td>
                    <td className="px-3 py-2">
                      <StatusBadge c={c} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">{formatDate(c.expires_at)}</td>
                    <td className="px-3 py-2">{c.patient?.first_name ?? "—"}</td>
                    <td className="px-3 py-2">
                      <RowActions
                        c={c}
                        busy={busy}
                        confirming={confirming === c.code}
                        onConfirm={() => setConfirming(c.code)}
                        onKeep={() => setConfirming(null)}
                        onExpire={() => expire(c)}
                        onResend={() => resend(c.code)}
                        onHandout={() => setHandout(c)}
                        onCopy={() => copy(c.code)}
                        onInviteAgain={() => setInviting({ firstName: c.invite.first_name })}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

/** The code's status as a badge: shape and words as well as colour, like the flags on the patient list. */
function StatusBadge({ c }) {
  const words = codeStatus(c);
  const look =
    c.status === "redeemed"
      ? "border-mint text-mint"
      : c.status === "expired"
        ? "border-dashed border-ink-soft text-ink-soft"
        : "border-ink text-ink";
  return (
    <span
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border-2 px-3 py-0.5 text-base font-bold ${look}`}
    >
      {c.status === "redeemed" && <CheckIcon className="size-5 shrink-0" />}
      {words === "Not sent" && <AlertIcon className="size-5 shrink-0" />}
      {words}
    </span>
  );
}

function RowActions({ c, busy, confirming, onConfirm, onKeep, onExpire, onResend, onHandout, onCopy, onInviteAgain }) {
  const name = spaced(c.code);
  if (c.status === "expired" && c.invite) {
    return (
      <SmallButton onClick={onInviteAgain} aria-label={`Invite ${c.invite.first_name} again`}>
        Invite again
      </SmallButton>
    );
  }
  if (c.status !== "active") return null;
  if (confirming) {
    return (
      <span
        role="group"
        aria-label={c.invite ? `Cancel the invitation to ${c.invite.first_name}?` : `Expire ${name}?`}
        className="flex flex-wrap items-center gap-2"
      >
        <span className="font-bold">{c.invite ? "Cancel this invitation?" : "Stop this code working?"}</span>
        <SmallButton onClick={onExpire} disabled={busy}>
          {c.invite ? "Yes, cancel" : "Yes, expire"}
        </SmallButton>
        <SmallButton onClick={onKeep}>Keep it</SmallButton>
      </span>
    );
  }
  return (
    <span className="flex gap-2">
      {c.invite && (
        <SmallButton onClick={onResend} disabled={busy} aria-label={`Resend the invitation to ${c.invite.first_name}`}>
          Resend
        </SmallButton>
      )}
      <SmallButton onClick={onHandout} aria-label={`Show handout for ${name}`}>
        Handout
      </SmallButton>
      <SmallButton onClick={onCopy} aria-label={`Copy ${name}`}>
        Copy
      </SmallButton>
      <SmallButton
        onClick={onConfirm}
        aria-label={c.invite ? `Cancel the invitation to ${c.invite.first_name}` : `Expire ${name}`}
      >
        {c.invite ? "Cancel" : "Expire"}
      </SmallButton>
    </span>
  );
}
