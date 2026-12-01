import { useState } from "react";
import { expireReferralCode, resendInvite } from "@/api/index.js";
import { SmallButton } from "@/components/clinician/common.jsx";
import { formatDate } from "@/lib/format.js";
import { InviteForm, codeStatus, sentMessage } from "@/components/clinician/Invites.jsx";

/**
 * The invite form, and everyone invited who hasn't joined yet, so at the first visit the clinician can
 * see the email went out (and resend or cancel it) before the patient leaves. Once they join, they move
 * to the table. Run-out and cancelled invites live on Referral codes, which can send them again.
 */
export function InviteSection({ inviting, invites, onClose, onChange }) {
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
      <p aria-live="polite" className="font-bold empty:hidden">
        {message}
      </p>
      {invites?.length > 0 && (
        <section aria-labelledby="waiting-heading" className="flex flex-col gap-2">
          <h2 id="waiting-heading" className="text-xl font-bold">
            Waiting to join ({invites.length})
          </h2>
          <ul className="flex flex-col divide-y divide-ink/15 border-y border-ink/15">
            {invites.map((c) => (
              <li key={c.code} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div>
                  <p className="font-bold">{c.invite.first_name}</p>
                  <p className="break-all text-ink-soft">
                    {c.invite.email} · {codeStatus(c)}
                    {c.invite.sent_at ? ` ${formatDate(c.invite.sent_at)}` : ""} · works until{" "}
                    {formatDate(c.expires_at)}
                  </p>
                </div>
                {confirming === c.code ? (
                  <span
                    role="group"
                    aria-label={`Cancel the invitation to ${c.invite.first_name}?`}
                    className="flex flex-wrap items-center gap-2"
                  >
                    <span className="font-bold">Cancel this invitation?</span>
                    <SmallButton onClick={() => act(c, "cancel")} disabled={busy}>
                      Yes, cancel
                    </SmallButton>
                    <SmallButton onClick={() => setConfirming(null)}>Keep it</SmallButton>
                  </span>
                ) : (
                  <span className="flex flex-wrap gap-2">
                    <SmallButton
                      onClick={() => act(c, "resend")}
                      disabled={busy}
                      aria-label={`Resend the invitation to ${c.invite.first_name}`}
                    >
                      Resend
                    </SmallButton>
                    <SmallButton
                      onClick={() => setConfirming(c.code)}
                      aria-label={`Cancel the invitation to ${c.invite.first_name}`}
                    >
                      Cancel
                    </SmallButton>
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
