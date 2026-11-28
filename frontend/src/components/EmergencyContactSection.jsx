import { useEffect, useState } from "react";
import { getEmergencyContact } from "../api/index.js";
import Button from "./Button.jsx";

/**
 * The patient's emergency contact, with a phone link that works on phones and tablets.
 * editable: the Help page offers Change / Add; the session Help popup doesn't, because editing would
 * leave the exercise.
 */
export default function EmergencyContactSection({ editable = true, headingLevel = 2 }) {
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
  const Heading = `h${headingLevel}`;

  return (
    <section aria-labelledby="contact-heading" className="flex flex-col gap-4">
      <Heading id="contact-heading" className="text-title font-bold">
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
          {editable && (
            <Button to="/help/contact" variant="secondary">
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
              : "You haven’t added anyone yet. After your exercise, you can add someone to call from the Help page."}
          </p>
          {editable && (
            <Button to="/help/contact" variant="secondary">
              Add someone to call
            </Button>
          )}
        </div>
      )}
    </section>
  );
}
