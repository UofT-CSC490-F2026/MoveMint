import { useCallback, useEffect, useRef, useState } from "react";
import { createReferralCode, expireReferralCode, listReferralCodes } from "../../api/index.js";
import { LoadState, SmallButton, formatDate } from "../../components/clinician/common.jsx";

const STATUS = { active: "Unused", redeemed: "Used", expired: "Expired" };
const spaced = (code) => `${code.slice(0, 4)} ${code.slice(4)}`;

export default function ReferralCodes() {
  const [state, setState] = useState({ status: "loading", codes: null });
  const [days, setDays] = useState("14");
  const [busy, setBusy] = useState(false);
  const [handout, setHandout] = useState(null); // the code shown as a printable handout
  const [confirming, setConfirming] = useState(null);
  const [message, setMessage] = useState(null);
  const handoutRef = useRef(null);

  const load = useCallback(() => {
    listReferralCodes()
      .then((codes) => setState({ status: "ready", codes }))
      .catch(() => setState((s) => ({ status: s.codes ? "ready" : "error", codes: s.codes })));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (handout) handoutRef.current?.focus();
  }, [handout]);

  async function create() {
    setBusy(true);
    setMessage(null);
    try {
      const code = await createReferralCode(Number(days));
      setState((s) => ({ ...s, codes: [code, ...(s.codes ?? [])] }));
      setHandout(code);
    } catch {
      setMessage("Couldn’t create a code. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function expire(code) {
    setBusy(true);
    try {
      const updated = await expireReferralCode(code);
      setState((s) => ({ ...s, codes: s.codes.map((c) => (c.code === code ? updated : c)) }));
      setMessage(`${spaced(code)} no longer works.`);
      if (handout?.code === code) setHandout(null);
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
        <h1 className="text-[2rem] font-bold tracking-[-0.01em]">Referral codes</h1>
        <p className="mt-1 max-w-3xl text-ink-soft">
          A patient signs up with one of your codes, then appears on your Patients list. Each code works once.
        </p>
      </header>

      <div className="flex flex-wrap items-end gap-3 print:hidden">
        <label className="flex flex-col gap-1 font-bold">
          Code works for
          <select value={days} onChange={(event) => setDays(event.target.value)} className="min-h-11 rounded-control border-2 border-ink bg-ground px-2 font-normal">
            {[7, 14, 30, 60, 90].map((n) => (
              <option key={n} value={n}>{n} days</option>
            ))}
          </select>
        </label>
        <SmallButton variant="primary" onClick={create} disabled={busy}>
          {busy ? "Working…" : "Create a code"}
        </SmallButton>
      </div>

      <p aria-live="polite" className="font-bold print:hidden">{message}</p>

      {handout && (
        <section
          ref={handoutRef}
          tabIndex={-1}
          aria-labelledby="handout-heading"
          className="max-w-3xl rounded-control border-4 border-mint p-6 outline-none print:max-w-none print:border-0 print:p-0"
        >
          <h2 id="handout-heading" className="text-[2rem] font-bold">Your MoveMint code</h2>
          <p className="tabular mt-2 text-[3.5rem] font-bold tracking-[0.15em] text-mint">{spaced(handout.code)}</p>
          <p className="text-xl">Use it by {formatDate(handout.expires_at)}.</p>
          <ol className="mt-4 flex list-decimal flex-col gap-2 pl-8 text-xl">
            <li>Open MoveMint on your computer or tablet.</li>
            <li>Choose “I have a code”.</li>
            <li>Type the code above. Capital letters and spaces don’t matter.</li>
            <li>Type your email. We will email you a code with 6 numbers to type in. A family member can help.</li>
          </ol>
          <div className="mt-6 flex flex-wrap gap-3 print:hidden">
            <SmallButton onClick={() => copy(handout.code)}>Copy code</SmallButton>
            <SmallButton onClick={() => window.print()}>Print handout</SmallButton>
            <SmallButton onClick={() => setHandout(null)}>Close</SmallButton>
          </div>
        </section>
      )}

      <section aria-labelledby="codes-heading" className={`flex flex-col gap-3 ${handout ? "print:hidden" : ""}`}>
        <h2 id="codes-heading" className="text-xl font-bold">Your codes</h2>
        {state.status !== "ready" ? (
          <LoadState status={state.status} what="your codes" onRetry={load} />
        ) : state.codes.length === 0 ? (
          <p className="text-ink-soft">No codes yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[44rem] border-collapse text-left">
              <thead>
                <tr className="border-b-2 border-ink">
                  {["Code", "Status", "Created", "Works until", "Used by", ""].map((label, i) => (
                    <th key={label || i} scope="col" className="px-3 py-2 font-bold">
                      {label || <span className="sr-only">Actions</span>}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {state.codes.map((c) => (
                  <tr key={c.code} className="border-b border-ink/15 align-middle">
                    <th scope="row" className="tabular px-3 py-2 font-bold tracking-[0.08em]">{spaced(c.code)}</th>
                    <td className="px-3 py-2">{STATUS[c.status] ?? c.status}</td>
                    <td className="px-3 py-2">{formatDate(c.created_at)}</td>
                    <td className="px-3 py-2">{formatDate(c.expires_at)}</td>
                    <td className="px-3 py-2">{c.patient?.first_name ?? "—"}</td>
                    <td className="px-3 py-2">
                      {c.status === "active" && (
                        confirming === c.code ? (
                          <span role="group" aria-label={`Expire ${spaced(c.code)}?`} className="flex flex-wrap items-center gap-2">
                            <span className="font-bold">Stop this code working?</span>
                            <SmallButton onClick={() => expire(c.code)} disabled={busy}>Yes, expire</SmallButton>
                            <SmallButton onClick={() => setConfirming(null)}>Keep it</SmallButton>
                          </span>
                        ) : (
                          <span className="flex flex-wrap gap-2">
                            <SmallButton onClick={() => setHandout(c)} aria-label={`Show handout for ${spaced(c.code)}`}>Handout</SmallButton>
                            <SmallButton onClick={() => copy(c.code)} aria-label={`Copy ${spaced(c.code)}`}>Copy</SmallButton>
                            <SmallButton onClick={() => setConfirming(c.code)} aria-label={`Expire ${spaced(c.code)}`}>Expire</SmallButton>
                          </span>
                        )
                      )}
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
