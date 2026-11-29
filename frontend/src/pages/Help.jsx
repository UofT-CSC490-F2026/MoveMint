import { useLocation } from "react-router-dom";
import { useAuth } from "../auth/AuthContext.jsx";
import Button from "../components/Button.jsx";
import DisplaySettings from "../components/DisplaySettings.jsx";
import EmergencyContactSection from "../components/EmergencyContactSection.jsx";
import { Notice } from "../components/TextField.jsx";
import { CONTACT_SAVED } from "./EmergencyContact.jsx";
import ClinicianHelp from "./clinician/ClinicianHelp.jsx";


/**
 * Open to everyone. Clinicians get their own page (ClinicianHelp), styled like the rest of their screens.
 * Patients and anyone signed out: what to do if unwell and, for patients, who to call (also in Settings, where it's
 * changed from either page). Account choices (text size, reminders, email, sign out) are in Settings; Help points there. Before signing in, text size and
 * colours are here, since Settings needs an account.
 */
export default function Help() {
  const { status, user, signOut } = useAuth();
  const location = useLocation();
  const signedIn = status === "signedIn";
  const patient = signedIn && user.role === "patient";

  if (signedIn && user.role === "clinician") return <ClinicianHelp />;

  return (
    <section className="flex max-w-3xl flex-col gap-10">
      <header>
        <h1 className="text-display font-bold tracking-[-0.02em]">Help</h1>
        {CONTACT_SAVED[location.state?.saved] && (
          <div className="mt-6">
            <Notice>{CONTACT_SAVED[location.state.saved]}</Notice>
          </div>
        )}
      </header>

      <section aria-labelledby="unwell-heading" className="flex flex-col gap-4">
        <h2 id="unwell-heading" className="text-title font-bold">
          If you feel unwell
        </h2>
        <p className="text-lead [text-wrap:pretty]">Stop exercising and sit down on your chair. Rest until you feel better.</p>
        <div className="rounded-control border-4 border-ink p-6">
          <p className="text-title font-bold [text-wrap:balance]">Call 911 now if you have:</p>
          <ul className="mt-3 flex list-disc flex-col gap-1 pl-7 text-lead">
            <li>chest pain or pressure</li>
            <li>trouble breathing</li>
            <li>a sudden bad headache, or you feel faint</li>
            <li>a fall where you are hurt</li>
          </ul>
        </div>
      </section>

      {patient && <EmergencyContactSection />}

      {/* Signed in, it's in Settings; before that (Welcome, sign-in, the code step) it's here. */}
      {!signedIn && <DisplaySettings />}

      {signedIn && (
        <section aria-labelledby="settings-heading" className="flex flex-col items-start gap-4 border-t-2 border-ink/15 pt-8">
          <h2 id="settings-heading" className="text-title font-bold">
            Looking for settings?
          </h2>
          <p className="text-lead text-ink-soft [text-wrap:pretty]">
            Reminders, your emergency contact, text size, your time zone, your email and signing out are in Settings.
          </p>
          <Button to="/settings" variant="secondary">
            Go to Settings
          </Button>
        </section>
      )}

      {status === "needsCode" && (
        <section aria-labelledby="account-heading" className="border-t-2 border-ink/15 pt-8">
          <h2 id="account-heading" className="text-title font-bold">
            Your account
          </h2>
          <p className="mt-3 text-lead text-ink-soft">You are signed in. On a shared computer, sign out when you are done.</p>
          <Button variant="secondary" className="mt-6" onClick={() => signOut()}>
            Sign out
          </Button>
        </section>
      )}

      <Button to={signedIn ? "/" : "/welcome"} variant="secondary" className="self-start">
        {signedIn ? "Back to Today" : "Back"}
      </Button>
    </section>
  );
}
