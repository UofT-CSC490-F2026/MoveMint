import { useState } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import { Page, WorkEmail, firstRun } from "@/components/clinician-invite/parts.jsx";
import { SignInStep } from "@/components/clinician-invite/SignInStep.jsx";
import { AcceptStep } from "@/components/clinician-invite/AcceptStep.jsx";
import { FirstRun } from "@/components/clinician-invite/FirstRun.jsx";

/**
 * Where a clinic's emailed invitation lands (APP_URL/clinician-invite; the link carries nothing). They sign
 * in, or create their account, with the address the invitation went to; the backend finds the invitation by
 * that verified email. Then: accept it (or "This isn't me"), and check their details once.
 *
 * What shows comes from the sign-in status: signedOut → email and code; needsInviteAccept → the invitation;
 * needsCode → no invitation for this email; a patient → use your work email; a new clinician → their details.
 */
export default function ClinicianInvite() {
  const auth = useAuth();
  const [came, setCame] = useState(false); // signed in on this page (so a patient is told why, not redirected)
  const [showDetails, setShowDetails] = useState(firstRun.get);

  if (auth.status === "signedOut") return <SignInStep onSignedIn={() => setCame(true)} />;
  if (auth.status === "needsInviteAccept")
    return <AcceptStep onAccepted={() => (firstRun.set(true), setShowDetails(true))} />;
  if (auth.status === "needsCode") return <NoInvite />;
  if (auth.status === "noClinic") return <Navigate to="/no-clinic" replace />;
  if (auth.user?.role === "clinician") {
    return showDetails ? <FirstRun /> : <Navigate to="/clinician/patients" replace />;
  }
  if (auth.user?.role === "patient" && came) return <WorkEmail />;
  return <Navigate to="/" replace />;
}

function NoInvite() {
  const auth = useAuth();
  return (
    <Page title="We couldn’t find an invitation">
      <p className="text-lead [text-wrap:pretty]">
        There is no clinic invitation for the email you signed in with. Check the invitation email and sign in with the
        address it was sent to, or ask your clinic to invite this address.
      </p>
      <Button variant="secondary" onClick={() => auth.signOut()} className="self-start">
        Sign out and try again
      </Button>
    </Page>
  );
}
