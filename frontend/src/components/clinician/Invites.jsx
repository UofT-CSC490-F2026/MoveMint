// Inviting a patient by email: the form, and how an invite's status and sending are put in words.
// Used on Referral codes and on the Patients list (the first visit, before the patient has a page).
import { useEffect, useRef, useState } from "react";
import { createInvite } from "@/api/index.js";
import { SmallButton } from "@/components/clinician/common.jsx";
import Input from "@/components/ui/Input.jsx";
import ErrorText from "@/components/ui/ErrorText.jsx";

const STATUS = { active: "Unused", redeemed: "Used", expired: "Expired" };
// Invites: Joined tells the clinician what they need. Whether the email was opened isn't tracked.
const INVITE_STATUS = { active: "Sent", redeemed: "Joined", expired: "Expired" };
const NOT_SENT = new Set(["failed", "not_sent"]);
const looksLikeEmail = (value) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());

export const spaced = (code) => `${code.slice(0, 4)} ${code.slice(4)}`;

/** A code's status in words: Unused / Used / Expired, or for an invite Sent / Not sent / Joined / Expired. */
export function codeStatus(c) {
  if (!c.invite) return STATUS[c.status] ?? c.status;
  if (c.status === "active" && NOT_SENT.has(c.invite.delivery)) return "Not sent";
  return INVITE_STATUS[c.status] ?? c.status;
}

/** What happened to an email that was just sent, in plain words. */
export function sentMessage(c, again = false) {
  const to = c.invite.email;
  if (c.invite.delivery === "failed")
    return `Couldn’t send the email to ${to}. Try Resend, or give them the printed code.`;
  if (c.invite.delivery === "not_sent")
    return `Email is turned off on this server, so nothing was sent to ${to}. Give them the printed code.`;
  return `${again ? "Sent again" : "Invitation sent"} to ${to}.`;
}

/** First name and email, typed twice to catch mistakes: a wrong address means the patient can't join. */
export function InviteForm({ startName, days, onSent, onCancel }) {
  const [values, setValues] = useState({ firstName: startName, email: "", again: "" });
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const first = useRef(null);
  const refs = { firstName: first, email: useRef(null), again: useRef(null) };
  useEffect(() => {
    (startName ? refs.email : first).current?.focus();
    // Once, when the form opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const set = (name) => (event) => setValues((v) => ({ ...v, [name]: event.target.value }));

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const found = {};
    if (!values.firstName.trim()) found.firstName = "Type their first name.";
    if (!values.email.trim()) found.email = "Type their email.";
    else if (!looksLikeEmail(values.email)) found.email = "Check the email. It looks like name@example.com.";
    if (!found.email && values.again.trim().toLowerCase() !== values.email.trim().toLowerCase()) {
      found.again = "The two emails don’t match. Check both.";
    }
    setErrors(found);
    const wrong = ["firstName", "email", "again"].find((name) => found[name]);
    if (wrong) return refs[wrong].current?.focus();
    setBusy(true);
    try {
      onSent(await createInvite({ firstName: values.firstName.trim(), email: values.email.trim(), daysValid: days }));
    } catch (error) {
      if (error.code === "invalid_email") {
        setErrors({ email: error.message });
        refs.email.current?.focus();
      } else {
        setErrors({ form: error.message || "Couldn’t send the invitation. Try again." });
      }
    } finally {
      setBusy(false);
    }
  }

  const field = (name, label, props) => (
    <div className="flex flex-col gap-1">
      <label className="flex flex-col gap-1 font-bold">
        {label}
        <Input
          className="w-80 max-w-full"
          ref={refs[name]}
          value={values[name]}
          onChange={set(name)}
          aria-invalid={Boolean(errors[name])}
          aria-describedby={errors[name] ? `invite-${name}-error` : undefined}
          {...props}
        />
      </label>
      {errors[name] && (
        <p id={`invite-${name}-error`} className="text-vermilion">
          {errors[name]}
        </p>
      )}
    </div>
  );

  return (
    <form
      onSubmit={submit}
      noValidate
      aria-labelledby="invite-heading"
      className="flex max-w-3xl flex-col gap-4 rounded-control border-2 border-ink/20 p-5 print:hidden"
    >
      <h2 id="invite-heading" className="text-xl font-bold">
        Invite by email
      </h2>
      <p className="text-ink-soft">
        They get an email from MoveMint with a Start button. Only this email can use the invitation, and it works for{" "}
        {days} days. The email names you and them, and nothing about their health.
      </p>
      {field("firstName", "Their first name", { autoComplete: "off", maxLength: 100 })}
      {field("email", "Their email", { type: "email", autoComplete: "off", autoCapitalize: "none", spellCheck: false })}
      {field("again", "Their email again", {
        type: "email",
        autoComplete: "off",
        autoCapitalize: "none",
        spellCheck: false,
      })}
      {errors.form && <ErrorText>{errors.form}</ErrorText>}
      <div className="flex flex-wrap gap-3">
        <SmallButton type="submit" variant="primary" disabled={busy}>
          {busy ? "Sending…" : "Send invitation"}
        </SmallButton>
        <SmallButton onClick={onCancel}>Don’t send</SmallButton>
      </div>
    </form>
  );
}
