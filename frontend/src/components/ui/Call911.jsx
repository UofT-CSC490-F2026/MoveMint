import { CALL_911_NOW_IF, CALL_911_SIGNS } from "@/copy/safety.js";
import { AlertIcon } from "@/components/ui/Icons.jsx";

/**
 * The "Call 911 now if you have:" box: the strongest thing on any screen it's on. One component, so Help,
 * the session's Help and "I feel unwell" always show the same signs in the same way.
 * alert: announce it as soon as it appears (the "I feel unwell" screen), not just when read.
 */
export default function Call911({ alert = false, className = "" }) {
  return (
    <div
      role={alert ? "alert" : undefined}
      className={`rounded-control border-4 border-ink bg-ground p-6 ${className}`}
    >
      <p className="flex items-center gap-3 text-title font-bold [text-wrap:balance]">
        <AlertIcon className="size-10 shrink-0" />
        {CALL_911_NOW_IF}
      </p>
      <ul className="mt-3 flex list-disc flex-col gap-2 pl-7 text-lead">
        {CALL_911_SIGNS.map((sign) => (
          <li key={sign}>{sign}</li>
        ))}
      </ul>
    </div>
  );
}
