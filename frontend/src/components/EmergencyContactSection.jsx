import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { getEmergencyContact } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import { contactChannel } from "@/lib/contactChannel.js";
import Button from "@/components/Button.jsx";
import Heading from "@/components/Heading.jsx";

/**
 * The patient's emergency contact, with a phone link that works on phones and tablets.
 * Shown in Settings and on Help. editable: both offer Change / Add (the edit page returns to whichever
 * page it came from); the session Help popup doesn't, because editing would leave the exercise.
 */
export default function EmergencyContactSection({ editable = true, headingLevel }) {
  const location = useLocation();
  const smsEnabled = Boolean(useAuth().user?.smsEnabled);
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
  const by = contactChannel(contact, smsEnabled);
  const change = editable ? "To change this, press Change." : "You can change this in Settings.";

  return (
    <section aria-labelledby="contact-heading" className="flex flex-col gap-4">
      <Heading id="contact-heading" level={headingLevel}>
        Your emergency contact
      </Heading>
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
        // flex-1: where the section is stretched (Help, beside the unwell advice) the card fills it; elsewhere no change.
        <div className="flex flex-1 flex-col gap-4 rounded-control border-4 border-mint bg-mint-pale p-6 sm:flex-row sm:items-center sm:justify-between">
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
            {contact.email && <p className="text-body break-all">{contact.email}</p>}
            <p className="text-body text-ink-soft">
              {!contact.notifyWhenUnwell
                ? `They won’t be told if you press “I feel unwell”. ${change}`
                : by
                  ? `We ${by} them if you press “I feel unwell”.`
                  : `We can’t tell them if you press “I feel unwell” until you add their email. ${change}`}
            </p>
          </div>
          {editable && (
            <Button to="/settings/contact" state={{ from: location.pathname }} variant="secondary">
              Change
            </Button>
          )}
        </div>
      )}
      {status === "ready" && !contact && (
        <div className="flex flex-col items-start gap-4">
          <p className="text-lead text-ink-soft [text-wrap:pretty]">
            {editable
              ? "You haven’t added anyone yet. Add a family member, friend or neighbour you would call if you don’t feel well."
              : "You haven’t added anyone yet. After your exercise, you can add someone to call in Settings."}
          </p>
          {editable && (
            <Button to="/settings/contact" state={{ from: location.pathname }} variant="secondary">
              Add someone to call
            </Button>
          )}
        </div>
      )}
    </section>
  );
}
