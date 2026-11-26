import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { getEmergencyContact } from "../api/index.js";
import { useAuth } from "../auth/AuthContext.jsx";
import Button from "../components/Button.jsx";
import DisplaySettings from "../components/DisplaySettings.jsx";
import { Notice } from "../components/TextField.jsx";

const SAVED = { contact: "Saved. This is who we will show when you feel unwell.", removed: "Your emergency contact was removed." };

/**
 * Open to everyone: what to do if unwell and, for patients, who to call. Account choices (text size,
 * reminders, password, sign out) are in Settings; Help points there. Before signing in, text size and
 * colours are here, since Settings needs an account.
 */
export default function Help() {
  const { status, user, signOut } = useAuth();
  const location = useLocation();
  const signedIn = status === "signedIn";
  const patient = signedIn && user.role === "patient";

  return (
    <section className="flex max-w-3xl flex-col gap-10">
      <header>
        <h1 className="text-display font-bold tracking-[-0.02em]">Help</h1>
        {SAVED[location.state?.saved] && (
          <div className="mt-6">
            <Notice>{SAVED[location.state.saved]}</Notice>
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

      {patient && <ContactSection />}

      {/* Signed in, it's in Settings; before that (Welcome, sign-in, the code step) it's here. */}
      {!signedIn && <DisplaySettings />}

      {signedIn && (
        <section aria-labelledby="settings-heading" className="flex flex-col items-start gap-4 border-t-2 border-ink/15 pt-8">
          <h2 id="settings-heading" className="text-title font-bold">
            Looking for settings?
          </h2>
          <p className="text-lead text-ink-soft [text-wrap:pretty]">
            {patient
              ? "Text size, reminders, your time zone, your password and signing out are in Settings."
              : "Your alert email, password, sign-in app, text size and signing out are in Settings."}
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
        {patient ? "Back to Today" : signedIn ? "Back to Patients" : "Back"}
      </Button>
    </section>
  );
}

function ContactSection() {
  const [state, setState] = useState({ status: "loading", contact: null });
  useEffect(() => {
    let current = true;
    getEmergencyContact()
      // Anything without a name and phone counts as no contact, so a bad answer can't break Help.
      .then((contact) => current && setState({ status: "ready", contact: contact?.name && contact?.phone ? contact : null }))
      .catch(() => current && setState({ status: "error", contact: null }));
    return () => {
      current = false;
    };
  }, []);
  const { status, contact } = state;

  return (
    <section aria-labelledby="contact-heading" className="flex flex-col gap-4">
      <h2 id="contact-heading" className="text-title font-bold">
        Your emergency contact
      </h2>
      {status === "loading" && (
        <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
          Getting your contact…
        </p>
      )}
      {status === "error" && (
        <p role="alert" className="text-lead">
          We could not load your contact right now. Check that your internet is on.
        </p>
      )}
      {status === "ready" && contact && (
        <div className="flex flex-col gap-4 rounded-control border-4 border-mint bg-mint-pale p-6 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <p className="text-lead font-bold">
              {contact.name}
              {contact.relationship ? ` (${contact.relationship})` : ""}
            </p>
            <a
              href={`tel:${contact.phone.replace(/[^\d+]/g, "")}`}
              className="tabular inline-flex min-h-14 items-center text-title font-bold text-mint"
            >
              {contact.phone}
            </a>
            <p className="text-body text-ink-soft">
              {contact.textWhenUnwell
                ? "We text them if you press “I feel unwell”."
                : "We don’t text them. You can change this."}
            </p>
          </div>
          <Button to="/help/contact" variant="secondary">
            Change
          </Button>
        </div>
      )}
      {status === "ready" && !contact && (
        <div className="flex flex-col items-start gap-4">
          <p className="text-lead text-ink-soft [text-wrap:pretty]">
            You haven’t added anyone yet. Add a family member, friend or neighbour you would call if you don’t feel well.
          </p>
          <Button to="/help/contact" variant="secondary">
            Add someone to call
          </Button>
        </div>
      )}
    </section>
  );
}
