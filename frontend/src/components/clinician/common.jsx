// Shared pieces for the clinician screens: compact (16px) and dense, but still WCAG AA, and never
// colour alone: every flag is an icon plus words.
import { AlertIcon } from "@/components/Icons.jsx";

export const REASONS = {
  possible_fall: { label: "Possible fall", detail: "An unconfirmed camera fall report needs acknowledgement", urgent: true },
  unwell: { label: "Felt unwell", detail: "Has unwell reports nobody has acknowledged yet", urgent: true },
  needs_baseline: {
    label: "Needs first session",
    detail: "An exercise in today’s plan hasn’t been introduced in clinic yet, so it’s locked at home",
  },
  no_activity: { label: "No activity", detail: "Has a plan but did nothing in the last 7 days", urgent: true },
  low_adherence: { label: "Low adherence", detail: "Did under half of the planned exercises in the last 7 days" },
  no_plan: { label: "No plan", detail: "Nothing is planned for today" },
  new: { label: "New", detail: "Joined in the last 30 days. Adherence flags start after their first month", info: true },
};

/** unacknowledged: how many unwell reports still need acknowledging (shown on the "Felt unwell" flag). */
export function Flags({ reasons, unacknowledged = 0, none = "None" }) {
  if (!reasons.length) return <span className="text-base text-ink-soft">{none}</span>;
  return (
    <ul className="flex flex-wrap gap-2">
      {reasons.map((reason) => {
        const info = REASONS[reason] ?? { label: reason };
        return (
          <li
            key={reason}
            title={info.detail}
            className={[
              "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border-2 px-3 py-0.5 text-base font-bold",
              info.urgent ? "border-vermilion text-vermilion" : info.info ? "border-mint bg-mint-pale text-mint" : "border-ink-soft text-ink",
            ].join(" ")}
          >
            {info.urgent && <AlertIcon className="size-5 shrink-0" />}
            {info.label}
            {["unwell", "possible_fall"].includes(reason) && unacknowledged > 0 && (
              <span className="font-normal"> · {unacknowledged} to acknowledge</span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** Focus for a scrollable region (focusable so the keyboard can scroll it): a thin mint outline, like text fields (index.css). */
export const SCROLL_FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-mint";

const DATE = { year: "numeric", month: "short", day: "numeric" };
const DATE_TIME = { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" };

export const formatDate = (iso) => (iso ? new Date(iso).toLocaleDateString("en-CA", DATE) : "—");
export const formatDateTime = (iso) => (iso ? new Date(iso).toLocaleString("en-CA", DATE_TIME) : "—");
// Calendar dates from the API ("YYYY-MM-DD") are the patient's own days: read them without a time zone shift.
export const formatDay = (day, options = DATE) => new Date(`${day}T12:00:00Z`).toLocaleDateString("en-CA", { ...options, timeZone: "UTC" });

/** "today", "yesterday", "5 days ago", or "never": how fresh someone's data is. */
export function ago(iso, now = new Date()) {
  if (!iso) return "Never";
  const then = new Date(iso);
  const days = Math.floor((Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) -
    Date.UTC(then.getFullYear(), then.getMonth(), then.getDate())) / 864e5);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  return `${days} days ago`;
}

/**
 * A date in a dense table: how long ago ("11 days ago"), with the full date on hover and for screen readers,
 * never wrapping onto a second line.
 */
export function When({ iso, withTime = false, lower = false }) {
  const words = (text) => (lower ? text.toLowerCase() : text);
  if (!iso) return <span className="whitespace-nowrap">{words("Never")}</span>;
  const full = withTime ? formatDateTime(iso) : formatDate(iso);
  return (
    <time dateTime={iso} title={full} className="whitespace-nowrap">
      {words(ago(iso))}
      <span className="sr-only"> ({full})</span>
    </time>
  );
}

export const percent = (value) => (value === null || value === undefined ? "—" : `${Math.round(value * 100)}%`);

export function LoadState({ status, what, onRetry }) {
  if (status === "loading") {
    return (
      <p aria-live="polite" aria-busy="true" className="text-lg text-ink-soft">
        Loading {what}…
      </p>
    );
  }
  return (
    <div role="alert" className="max-w-2xl rounded-control border-2 border-ink p-5 text-base">
      <p className="font-bold">We couldn’t load {what}.</p>
      <p className="mt-1 text-ink-soft">Check your connection and try again.</p>
      <button type="button" onClick={onRetry} className="mt-3 min-h-11 rounded-control border-2 border-ink px-4 font-bold hover:bg-ground-deep">
        Try again
      </button>
    </div>
  );
}

/** A small button for dense screens (still at least 44px tall). */
export function SmallButton({ variant = "secondary", className = "", ...props }) {
  const look = variant === "primary" ? "bg-mint text-ground hover:bg-mint-deep border-mint" : "bg-ground text-ink border-ink hover:bg-ground-deep";
  return (
    <button
      type="button"
      className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-control border-2 px-4 text-base font-bold disabled:cursor-not-allowed disabled:opacity-60 ${look} ${className}`}
      {...props}
    />
  );
}
