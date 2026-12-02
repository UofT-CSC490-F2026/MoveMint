import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import { FormError } from "@/components/ui/TextField.jsx";
import { Page, SOMETHING_WRONG } from "@/components/clinician-invite/parts.jsx";

/** Step 2: what the invitation says, and accept it. */
export function AcceptStep({ onAccepted }) {
  const auth = useAuth();
  const navigate = useNavigate();
  const invite = auth.invite;
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const headingRef = useRef(null);
  useEffect(() => headingRef.current?.focus(), []);

  const as = invite.role === "head" ? "as a head of the clinic" : "as a clinician";
  const who = invite.invitedByFirstName;

  if (invite.status === "expired") {
    return (
      <Page title="This invitation has run out" headingRef={headingRef}>
        <p className="text-lead [text-wrap:pretty]">
          Ask {who ?? "MoveMint"} to send you a new invitation to {invite.clinicName}.
        </p>
        <Button variant="secondary" onClick={() => auth.signOut()} className="self-start">
          Sign out
        </Button>
      </Page>
    );
  }

  async function accept() {
    setBusy(true);
    setError("");
    try {
      onAccepted();
      const status = await auth.acceptInvite();
      if (status !== "signedIn") navigate("/", { replace: true });
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : SOMETHING_WRONG);
      setBusy(false);
    }
  }

  return (
    <Page title={`Hello, ${invite.firstName}`} headingRef={headingRef} step={3}>
      <p className="text-lead [text-wrap:pretty]">
        {who ? (
          <>
            {who} invited you to join <strong>{invite.clinicName}</strong> {as}.
          </>
        ) : (
          <>
            MoveMint set up <strong>{invite.clinicName}</strong> for you. You’ll join {as}.
          </>
        )}
      </p>
      <p className="text-body text-ink-soft [text-wrap:pretty]">
        You’ll see the patients on your care teams. Everything you look at or change is recorded in each patient’s
        access history.
      </p>
      <FormError>{error}</FormError>
      <div className="flex flex-col gap-4 sm:flex-row">
        <Button size="hero" onClick={accept} disabled={busy}>
          {busy ? "Joining…" : "Accept and continue"}
        </Button>
        <Button variant="secondary" onClick={() => auth.signOut()}>
          This isn’t me
        </Button>
      </div>
    </Page>
  );
}
