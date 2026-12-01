import { useState } from "react";
import { acknowledgeUnwellReport } from "@/api/index.js";
import { AlertIcon, CheckIcon } from "@/components/ui/Icons.jsx";
import { SmallButton } from "@/components/clinician/common.jsx";
import { formatDateTime } from "@/lib/format.js";
import { exerciseName } from "@/components/clinician/patient-detail/shared.jsx";

/** Unwell reports, newest first. Each stays "to acknowledge" until a clinician marks it seen. */
export function UnwellReports({ patientId, reports, onAcknowledged, canAcknowledge = true }) {
  const [busy, setBusy] = useState(null);
  const [message, setMessage] = useState("");
  const waiting = reports.filter((r) => !r.acknowledgedAt).length;

  async function acknowledge(report) {
    setBusy(report.id);
    setMessage("");
    try {
      const result = await acknowledgeUnwellReport(patientId, report.id);
      onAcknowledged(result);
      setMessage(
        `Acknowledged the report from ${formatDateTime(report.reportedAt)}.` +
          (result.unacknowledgedUnwell
            ? ` ${result.unacknowledgedUnwell} still to acknowledge.`
            : " None left to acknowledge."),
      );
    } catch {
      setMessage("Couldn’t acknowledge that report. Try again.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <section
      aria-labelledby="unwell-heading"
      className={`rounded-xl border bg-white/70 p-5 ${waiting ? "border-2 border-vermilion" : "border-ink/15"}`}
    >
      <h2 id="unwell-heading" className={`text-lg font-bold ${waiting ? "text-vermilion" : ""}`}>
        {reports.some((r) => r.details?.kind === "suspected_fall") ? "Safety reports" : "Felt unwell"} ({reports.length}
        ){waiting ? ` · ${waiting} to acknowledge` : ""}
      </h2>
      <ul className="mt-3 flex flex-col divide-y divide-ink/15">
        {reports.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
            <span>
              <span className="font-bold">{formatDateTime(r.reportedAt)}</span>
              {r.details?.kind === "suspected_fall" && (
                <span className="block font-bold text-vermilion">
                  Possible fall (unconfirmed):{" "}
                  {r.details.resolution === "requested_help" ? "asked for help" : "did not answer the check-in"}
                </span>
              )}
              {r.exerciseId && ` · during ${exerciseName(r.exerciseId).toLowerCase()}`}
              {r.details?.note && ` · “${r.details.note}”`}
              <AlertsSent alerts={r.alerts} />
            </span>
            {r.acknowledgedAt ? (
              <span className="text-ink-soft">
                Acknowledged{r.acknowledgedBy ? ` by ${r.acknowledgedBy.firstName}` : ""},{" "}
                {formatDateTime(r.acknowledgedAt)}
              </span>
            ) : (
              <SmallButton
                onClick={() => acknowledge(r)}
                disabled={busy !== null || !canAcknowledge}
                aria-label={`Acknowledge the report from ${formatDateTime(r.reportedAt)}`}
              >
                {busy === r.id ? "Saving…" : "Acknowledge"}
              </SmallButton>
            )}
          </li>
        ))}
      </ul>
      <p aria-live="polite" className="mt-2 font-bold empty:hidden">
        {message}
      </p>
      <p className="mt-2 text-sm text-ink-soft">
        The patient was shown their emergency contact and when to call 911. Alerts go to your alert email, and to the
        emergency contact by email if the patient agreed.
      </p>
    </section>
  );
}

const alertTo = (a) =>
  a.to === "clinician"
    ? "Email to you"
    : a.to === "emergency_contact"
      ? `${a.channel === "sms" ? "Text" : "Email"} to their emergency contact`
      : a.to;

const ALERT_STATUS = {
  sent: () => "sent",
  logged: () => "not sent (test mode: logged only)",
  pending: () => "not sent yet",
  failed: (a) => `failed, retrying${a.error ? ` (${a.error})` : ""}`,
  skipped: (a) => `not sent${a.error ? `: ${a.error}` : ""}`,
};

/** What was sent about one report, in words (sent / not sent and why), never colour alone. */
function AlertsSent({ alerts = [] }) {
  if (!alerts.length) return <span className="block text-ink-soft">No alerts were sent for this report.</span>;
  return (
    <span className="mt-1 flex flex-col">
      {alerts.map((a) => (
        // one alert per recipient and channel, so that's a stable key when the list reloads
        <span
          key={`${a.to}-${a.channel ?? ""}`}
          className={`flex items-center gap-1.5 ${a.status === "sent" ? "" : "font-bold"}`}
        >
          {a.status === "sent" ? (
            <CheckIcon className="size-5 shrink-0 text-mint" />
          ) : (
            <AlertIcon className="size-5 shrink-0" />
          )}
          {alertTo(a)}: {(ALERT_STATUS[a.status] ?? (() => a.status))(a)}
          {a.status === "sent" && a.sentAt && <span className="text-ink-soft"> · {formatDateTime(a.sentAt)}</span>}
        </span>
      ))}
    </span>
  );
}
