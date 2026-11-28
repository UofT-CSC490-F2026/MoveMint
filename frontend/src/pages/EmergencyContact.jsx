import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { getEmergencyContact, removeEmergencyContact, saveEmergencyContact } from "../api/index.js";
import { useAuth } from "../auth/AuthContext.jsx";
import Button from "../components/Button.jsx";
import { CheckIcon, PhoneIcon } from "../components/Icons.jsx";
import TextField, { FormError } from "../components/TextField.jsx";

/** What Settings and Help say after a save here (passed as location state `saved`). */
export const CONTACT_SAVED = {
  contact: "Saved. This is who we will show when you feel unwell.",
  removed: "Your emergency contact was removed.",
};

const PHONE = /^[0-9+()\-.\s]{7,32}$/;
const digits = (value) => (value.match(/\d/g) ?? []).length;

/**
 * Who to call when exercise doesn't go well. Shown on the "I feel unwell" screen, in Settings and on Help.
 * Opened from Settings (the default) or Help, and goes back there when done.
 * Matches the backend's rules: a name, and a phone number of 7 to 15 digits. The patient can also agree
 * that this person gets a text when they say they feel unwell (off until they choose it).
 */
export default function EmergencyContact() {
  const navigate = useNavigate();
  const fromHelp = useLocation().state?.from === "/help";
  const back = fromHelp ? "/help" : "/settings#safety";
  const [status, setStatus] = useState("loading"); // loading | ready | error
  const [hasContact, setHasContact] = useState(false);
  const [values, setValues] = useState({ name: "", phone: "", relationship: "", textWhenUnwell: false });
  const { user } = useAuth();
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const refs = { name: useRef(null), phone: useRef(null) };
  const headingRef = useRef(null);

  const load = () => {
    setStatus("loading");
    getEmergencyContact()
      .then((contact) => {
        setHasContact(Boolean(contact));
        setValues({ name: contact?.name ?? "", phone: contact?.phone ?? "", relationship: contact?.relationship ?? "",
          textWhenUnwell: Boolean(contact?.textWhenUnwell) });
        setStatus("ready");
      })
      .catch(() => setStatus("error"));
  };
  useEffect(load, []);
  useEffect(() => headingRef.current?.focus(), [status]);

  const set = (name) => (event) => setValues((v) => ({ ...v, [name]: event.target.value }));

  async function save(event) {
    event.preventDefault();
    const found = {};
    if (!values.name.trim()) found.name = "Type their name.";
    const phone = values.phone.trim();
    if (!phone) found.phone = "Type their phone number.";
    else if (!PHONE.test(phone) || digits(phone) < 7 || digits(phone) > 15) {
      found.phone = "Check the number. It should look like 416-555-0142.";
    }
    setErrors(found);
    if (found.name) return refs.name.current?.focus();
    if (found.phone) return refs.phone.current?.focus();
    setBusy(true);
    try {
      await saveEmergencyContact({ name: values.name.trim(), phone, relationship: values.relationship.trim() || null,
        textWhenUnwell: values.textWhenUnwell });
      navigate(back, { state: { saved: "contact" } });
    } catch {
      setErrors({ form: "We couldn't save this. Check that your internet is on, then try again." });
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      await removeEmergencyContact();
      navigate(back, { state: { saved: "removed" } });
    } catch {
      setErrors({ form: "We couldn't remove this. Check that your internet is on, then try again." });
      setBusy(false);
      setConfirmRemove(false);
    }
  }

  if (status === "loading") {
    return (
      <p aria-live="polite" aria-busy="true" className="text-lead text-ink-soft">
        Getting your contact…
      </p>
    );
  }
  if (status === "error") {
    return (
      <section role="alert" className="max-w-2xl">
        <h1 ref={headingRef} tabIndex={-1} className="text-display font-bold tracking-[-0.02em] outline-none">
          We could not load your contact
        </h1>
        <p className="mt-3 text-lead text-ink-soft">Check that your internet is on, then try again.</p>
        <Button variant="secondary" className="mt-8" onClick={load}>
          Try again
        </Button>
      </section>
    );
  }

  return (
    <form onSubmit={save} noValidate aria-labelledby="contact-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <header>
        <h1
          id="contact-heading"
          ref={headingRef}
          tabIndex={-1}
          className="text-display font-bold tracking-[-0.02em] outline-none [text-wrap:balance]"
        >
          {hasContact ? "Your emergency contact" : "Add someone to call"}
        </h1>
        <p className="mt-3 text-lead text-ink-soft [text-wrap:pretty]">
          A family member, friend or neighbour you would call if you don’t feel well. We show their number when you
          stop because you feel unwell.
        </p>
      </header>

      <TextField
        ref={refs.name}
        label="Their name"
        autoComplete="off"
        maxLength={100}
        value={values.name}
        onChange={set("name")}
        error={errors.name}
        inputClassName="max-w-xl"
      />
      <TextField
        ref={refs.phone}
        label="Their phone number"
        type="tel"
        inputMode="tel"
        autoComplete="off"
        maxLength={32}
        value={values.phone}
        onChange={set("phone")}
        error={errors.phone}
        inputClassName="max-w-md"
      />
      <TextField
        label="How do you know them? (you can leave this empty)"
        hint="For example: son, daughter, friend, neighbour."
        autoComplete="off"
        maxLength={50}
        value={values.relationship}
        onChange={set("relationship")}
        inputClassName="max-w-md"
      />

      <TextConsent
        on={values.textWhenUnwell}
        onChange={(on) => setValues((v) => ({ ...v, textWhenUnwell: on }))}
        contactName={values.name.trim() || "them"}
        yourName={user?.firstName ?? "Your name"}
      />

      <FormError>{errors.form}</FormError>

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button type="submit" size="hero" disabled={busy} className="sm:min-w-[20rem]">
          {busy ? "Saving…" : "Save"}
        </Button>
        <Button to={back} variant="secondary">
          {fromHelp ? "Back to Help" : "Back to Settings"}
        </Button>
      </div>

      {hasContact && (
        <div className="border-t-2 border-ink/15 pt-6">
          {confirmRemove ? (
            <div role="alertdialog" aria-labelledby="remove-question" className="flex flex-col gap-4">
              <p id="remove-question" className="text-lead font-bold">
                Remove {values.name || "this contact"}? You can add someone again later.
              </p>
              <div className="flex flex-wrap gap-4">
                <Button variant="secondary" onClick={remove} disabled={busy}>
                  Yes, remove
                </Button>
                <Button variant="secondary" onClick={() => setConfirmRemove(false)}>
                  Keep them
                </Button>
              </div>
            </div>
          ) : (
            <Button variant="secondary" onClick={() => setConfirmRemove(true)}>
              Remove this contact
            </Button>
          )}
        </div>
      )}
    </form>
  );
}

/**
 * The patient's choice to text their contact when they say they feel unwell. Shows the exact message,
 * so it's clear nothing else about their health is sent.
 */
function TextConsent({ on, onChange, contactName, yourName }) {
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="text-lead font-bold">Text them if you feel unwell?</legend>
      <label
        className={[
          "flex min-h-24 cursor-pointer items-center gap-4 rounded-control border-4 bg-ground px-5 py-3",
          "has-[input:focus-visible]:outline-4 has-[input:focus-visible]:outline-offset-4 has-[input:focus-visible]:outline-ink",
          on ? "border-mint" : "border-ink hover:bg-ground-deep",
        ].join(" ")}
      >
        <input
          type="checkbox"
          className="sr-only"
          checked={on}
          onChange={(event) => onChange(event.target.checked)}
          aria-describedby="text-consent-detail"
        />
        <PhoneIcon className="size-12 shrink-0 text-mint" />
        <span className="flex-1 text-lead font-bold [text-wrap:pretty]">
          Yes, text {contactName} when I press “I feel unwell”
        </span>
        <span
          aria-hidden="true"
          className={[
            "flex size-14 shrink-0 items-center justify-center rounded-marker border-4",
            on ? "border-mint bg-mint text-ground" : "border-ink-soft bg-ground",
          ].join(" ")}
        >
          {on && <CheckIcon className="size-9" />}
        </span>
      </label>
      <div id="text-consent-detail" className="flex flex-col gap-2 text-body text-ink-soft [text-wrap:pretty]">
        <p>The text says only this:</p>
        <blockquote className="rounded-control border-l-4 border-mint bg-mint-pale px-4 py-3 text-ink">
          MoveMint: {yourName} reported feeling unwell during their exercises at 10:05 a.m. Please check on{" "}
          {yourName}.
        </blockquote>
        <p>Nothing else about your health is sent. Ask {contactName} first if that is all right with them.</p>
      </div>
    </fieldset>
  );
}
