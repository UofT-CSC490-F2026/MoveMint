import { useEffect, useRef, useState } from "react";
import { previewBulkReminders, sendBulkReminders } from "@/api/index.js";
import { SmallButton } from "@/components/clinician/common.jsx";

const CHANNEL = { sms: "by text", email: "by email" };
const WHY = {
  no_reminder: "hasn’t set up a daily reminder",
  sms_disabled: "their reminder is by text, and texts are turned off",
  paused: "programme is paused",
  discharged: "has been discharged",
  nothing_today: "nothing left to do today (a rest day, all done, or waiting for a first session)",
  reminded_today: "already had a reminder today",
  not_found: "is no longer your patient",
};
const OFF_MODES = ["off", "log"];

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const nameOf = (entry) => entry.firstName ?? "A patient";

/**
 * Send the selected patients their daily reminder now. Three steps: the bar ("3 selected · Send reminder…"),
 * the check (who gets one, who is skipped and why, then "Yes, send"), and what happened.
 */
/** onClear(keep = []): set the selection to keep (the reminders that failed, after a send). */
export default function BulkReminder({ selected, onClear, onSent }) {
  const [step, setStep] = useState("idle"); // idle | checking | confirm | sending | done
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const panel = useRef(null);

  // Move focus to the check (or the result) when it appears, so a keyboard or screen reader user lands on it.
  useEffect(() => {
    if (step === "confirm" || step === "done") panel.current?.focus();
  }, [step]);

  async function check() {
    setStep("checking");
    setError("");
    try {
      setPreview(await previewBulkReminders(selected));
      setStep("confirm");
    } catch {
      setError("Couldn’t check who can get a reminder. Try again.");
      setStep("idle");
    }
  }

  async function send() {
    setStep("sending");
    setError("");
    try {
      const sent = await sendBulkReminders(preview.willSend.map((p) => p.id));
      setResult(sent);
      setStep("done");
      onSent?.(sent);
    } catch {
      setError("Couldn’t send the reminders. Nothing was sent. Try again.");
      setStep("confirm");
    }
  }

  const close = () => {
    setStep("idle");
    setPreview(null);
    setResult(null);
    setError("");
  };

  if (step === "done") {
    const failed = result.results.filter((r) => r.outcome === "failed").map((r) => r.id);
    return (
      <Result
        result={result}
        panel={panel}
        onClose={() => {
          close();
          onClear(failed);
        }}
      />
    );
  }

  if (step === "confirm" || step === "sending") {
    const count = preview.willSend.length;
    return (
      <div
        ref={panel}
        tabIndex={-1}
        role="group"
        aria-labelledby="bulk-question"
        className="flex max-w-3xl flex-col gap-3 rounded-control border-2 border-ink p-4 focus:outline-none"
      >
        <p id="bulk-question" className="text-lg font-bold">
          {count
            ? `Send a reminder to ${plural(count, "patient")} now?`
            : "None of these patients can get a reminder now."}
        </p>
        {count > 0 && (
          <>
            <p className="text-ink-soft">
              Each gets their own daily reminder (what’s left to do today), the way they chose to receive it. It counts
              as today’s reminder, so they won’t get a second one later.
            </p>
            <div>
              <h3 className="font-bold">Will get one ({count})</h3>
              <ul className="mt-1 list-disc pl-6">
                {preview.willSend.map((p) => (
                  <li key={p.id}>
                    {p.firstName}, {CHANNEL[p.channel] ?? p.channel}
                  </li>
                ))}
              </ul>
            </div>
          </>
        )}
        <Skipped skipped={preview.skipped} />
        {count > 0 && OFF_MODES.includes(preview.notifyMode) && (
          <p role="note" className="rounded-control border-2 border-ink bg-ground-deep p-3 font-bold">
            Sending is turned off on this server, so nothing will actually reach patients.
          </p>
        )}
        {error && (
          <p role="alert" className="font-bold">
            {error}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          {count > 0 && (
            <SmallButton variant="primary" onClick={send} disabled={step === "sending"}>
              {step === "sending" ? "Sending…" : `Yes, send ${plural(count, "reminder")}`}
            </SmallButton>
          )}
          <SmallButton onClick={close} disabled={step === "sending"}>
            {count ? "Cancel" : "Close"}
          </SmallButton>
        </div>
      </div>
    );
  }

  if (!selected.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-control border-2 border-mint bg-mint-pale p-3">
      <p className="font-bold">{plural(selected.length, "patient")} selected</p>
      <SmallButton variant="primary" onClick={check} disabled={step === "checking"}>
        {step === "checking" ? "Checking…" : "Send reminder…"}
      </SmallButton>
      <SmallButton onClick={() => onClear()}>Clear selection</SmallButton>
      {error && (
        <p role="alert" className="basis-full font-bold">
          {error}
        </p>
      )}
    </div>
  );
}

function Skipped({ skipped }) {
  if (!skipped.length) return null;
  return (
    <div>
      <h3 className="font-bold">Won’t get one ({skipped.length})</h3>
      <ul className="mt-1 list-disc pl-6">
        {skipped.map((s) => (
          <li key={s.id}>
            {nameOf(s)}: {WHY[s.reason] ?? s.reason}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Result({ result, panel, onClose }) {
  const { sent = 0, failed = 0, not_sent: notSent = 0 } = result.counts ?? {};
  const failures = result.results.filter((r) => r.outcome === "failed");
  const headline =
    [
      sent && `Sent ${plural(sent, "reminder")}.`,
      notSent && `${plural(notSent, "reminder")} not sent: sending is turned off on this server.`,
      failed && `Couldn’t send ${plural(failed, "reminder")}.`,
    ]
      .filter(Boolean)
      .join(" ") || "No reminders were sent.";
  return (
    <div
      ref={panel}
      tabIndex={-1}
      role="status"
      className="flex max-w-3xl flex-col gap-3 rounded-control border-2 border-mint bg-mint-pale p-4 focus:outline-none"
    >
      <p className="text-lg font-bold">{headline}</p>
      {failures.length > 0 && (
        <p>
          Not delivered: {failures.map(nameOf).join(", ")}. They stay selected when you close this, so you can try again
          in a few minutes.
        </p>
      )}
      <Skipped skipped={result.skipped} />
      <p className="text-ink-soft">Each reminder is in that patient’s access history.</p>
      <div>
        <SmallButton onClick={onClose}>Done</SmallButton>
      </div>
    </div>
  );
}
