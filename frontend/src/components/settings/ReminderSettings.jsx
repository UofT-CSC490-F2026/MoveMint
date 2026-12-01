import { useEffect, useId, useState } from "react";
import { ApiError, getReminder, saveReminder } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import Heading from "@/components/ui/Heading.jsx";
import TextField, { FormError, Notice } from "@/components/ui/TextField.jsx";

// Every half hour from 6 a.m. to 9 p.m., as "09:00" for the server and "9:00 a.m." to read.
const TIMES = Array.from({ length: 31 }, (_, i) => {
  const minutes = 6 * 60 + i * 30;
  const value = `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
  return [value, spoken(value)];
});

export function spoken(value) {
  const [hour, minute] = value.split(":").map(Number);
  return `${hour % 12 || 12}:${String(minute).padStart(2, "0")} ${hour < 12 ? "a.m." : "p.m."}`;
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const digits = (value) => (value.match(/\d/g) ?? []).length;

/**
 * Settings > Daily reminder: one message a day at the time they choose, by email (or text, when texts are on:
 * GET /api/me smsEnabled). Only sent when there's something to do that day (never on rest days or once
 * everything is done). A text reminder saved before texts were turned off is shown, and email is offered.
 */
export default function ReminderSettings() {
  const smsEnabled = Boolean(useAuth().user?.smsEnabled);
  const [status, setStatus] = useState("loading");
  const [saved, setSaved] = useState(null);
  const [form, setForm] = useState({ enabled: false, time: "09:00", channel: "email", destination: "" });
  const [error, setError] = useState({});
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const timeId = useId();

  useEffect(() => {
    let current = true;
    getReminder()
      .then((reminder) => {
        if (!current) return;
        setSaved(reminder);
        if (reminder.enabled) {
          setForm(
            reminder.channel === "sms" && !smsEnabled
              ? { ...reminder, channel: "email", destination: "" }
              : { ...reminder },
          );
        }
        setStatus("ready");
      })
      .catch(() => current && setStatus("error"));
    return () => {
      current = false;
    };
  }, [smsEnabled]);

  const set = (change) => setForm((f) => ({ ...f, ...change }));

  async function save(event) {
    event.preventDefault();
    const found = {};
    const destination = form.destination.trim();
    if (form.enabled && form.channel === "email" && !EMAIL.test(destination)) {
      found.destination = "Type an email address, like name@example.com.";
    }
    if (form.enabled && form.channel === "sms" && (digits(destination) < 10 || digits(destination) > 15)) {
      found.destination = "Type a phone number that gets texts, like 416-555-0142.";
    }
    setError(found);
    if (found.destination) return;
    setBusy(true);
    setNotice("");
    try {
      const result = await saveReminder(form.enabled ? { ...form, destination } : { enabled: false });
      setSaved(result);
      setNotice(result.enabled ? "Saved. Your reminder is on." : "Saved. Reminders are off.");
    } catch (failure) {
      setError({
        form:
          failure instanceof ApiError && failure.code === "sms_disabled"
            ? "We can’t send reminders by text. Type your email instead."
            : "We couldn’t save this. Check the details and that your internet is on, then try again.",
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="reminder-heading" className="flex flex-col gap-5">
      <Heading id="reminder-heading">Daily reminder</Heading>
      {status === "loading" && <p className="text-lead text-ink-soft">Getting your reminder…</p>}
      {status === "error" && <p className="text-lead">We could not load your reminder right now.</p>}
      {status === "ready" && (
        <form onSubmit={save} noValidate className="flex flex-col gap-5">
          <p className="text-lead [text-wrap:pretty]">
            {!saved?.enabled
              ? "We can send you one message a day when your exercises are ready. Never on rest days."
              : saved.channel === "sms" && !smsEnabled
                ? "Your reminder was set to come by text, but we can’t send texts now. Type your email below to keep getting it."
                : `We remind you at ${spoken(saved.time)} by ${saved.channel === "sms" ? "text" : "email"} to ${saved.destination}.`}
          </p>
          <label className="flex min-h-16 cursor-pointer items-center gap-4 text-lead font-bold">
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(e) => set({ enabled: e.target.checked })}
              className="size-8 shrink-0 accent-[var(--color-mint)]"
            />
            Send me a daily reminder
          </label>

          {form.enabled && (
            <>
              <div>
                <label htmlFor={timeId} className="block text-lead font-bold">
                  At what time?
                </label>
                <select
                  id={timeId}
                  value={form.time}
                  onChange={(e) => set({ time: e.target.value })}
                  className="mt-3 min-h-16 w-full max-w-xs rounded-control border-4 border-ink bg-ground px-5 text-lead"
                >
                  {TIMES.map(([value, words]) => (
                    <option key={value} value={value}>
                      {words}
                    </option>
                  ))}
                  {!TIMES.some(([value]) => value === form.time) && (
                    <option value={form.time}>{spoken(form.time)}</option>
                  )}
                </select>
              </div>
              {smsEnabled && (
                <fieldset>
                  <legend className="text-lead font-bold">How?</legend>
                  <div className="mt-3 flex flex-wrap gap-4">
                    {[
                      ["sms", "By text message"],
                      ["email", "By email"],
                    ].map(([value, words]) => (
                      <label
                        key={value}
                        className={`flex min-h-16 cursor-pointer items-center gap-3 rounded-control border-4 px-5 text-lead font-bold ${
                          form.channel === value ? "border-mint" : "border-ink"
                        }`}
                      >
                        <input
                          type="radio"
                          name="reminder-channel"
                          value={value}
                          checked={form.channel === value}
                          onChange={() => set({ channel: value, destination: "" })}
                          className="size-7 accent-[var(--color-mint)]"
                        />
                        {words}
                      </label>
                    ))}
                  </div>
                </fieldset>
              )}
              <TextField
                label={form.channel === "sms" ? "Your phone number" : "Your email"}
                type={form.channel === "sms" ? "tel" : "email"}
                inputMode={form.channel === "sms" ? "tel" : "email"}
                autoComplete={form.channel === "sms" ? "tel" : "email"}
                maxLength={254}
                value={form.destination}
                onChange={(e) => set({ destination: e.target.value })}
                error={error.destination}
                inputClassName="max-w-md"
              />
            </>
          )}

          <FormError>{error.form}</FormError>
          <Notice>{notice}</Notice>
          <Button type="submit" variant="secondary" disabled={busy} className="self-start">
            {busy ? "Saving…" : "Save reminder"}
          </Button>
        </form>
      )}
    </section>
  );
}
