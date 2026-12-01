import { forwardRef, useId, useState } from "react";
import { AlertIcon } from "@/components/ui/Icons.jsx";

/**
 * A large labelled input: label above (never placeholder-only), optional hint, and the error right
 * under the field in words with an icon (not colour alone). type="password" gets a Show/Hide button.
 */
const TextField = forwardRef(function TextField(
  { label, hint, error, type = "text", size = "large", className = "", inputClassName = "", ...inputProps },
  ref,
) {
  const id = useId();
  const [shown, setShown] = useState(false);
  const isPassword = type === "password";
  const describedBy = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ") || undefined;
  const text = size === "code" ? "text-title font-bold tracking-[0.2em] uppercase" : "text-lead";

  return (
    <div className={className}>
      <label htmlFor={id} className="block text-lead font-bold">
        {label}
      </label>
      {hint && (
        <p id={`${id}-hint`} className="mt-1 text-body text-ink-soft [text-wrap:pretty]">
          {hint}
        </p>
      )}
      <div className="mt-3 flex flex-wrap items-stretch gap-3">
        <input
          ref={ref}
          id={id}
          type={isPassword && shown ? "text" : type}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={[
            "min-h-16 min-w-0 flex-1 basis-64 rounded-control border-4 bg-ground px-5 py-3 text-ink",
            error ? "border-ink border-l-[12px]" : "border-ink",
            text,
            inputClassName,
          ].join(" ")}
          {...inputProps}
        />
        {isPassword && (
          <button
            type="button"
            onClick={() => setShown((value) => !value)}
            aria-pressed={shown}
            aria-controls={id}
            className="min-h-16 rounded-control border-4 border-ink bg-ground px-6 text-lead font-bold text-ink hover:bg-ground-deep"
          >
            {shown ? "Hide password" : "Show password"}
          </button>
        )}
      </div>
      {error && (
        <p id={`${id}-error`} className="mt-3 flex items-start gap-3 text-lead font-bold text-ink [text-wrap:pretty]">
          <AlertIcon className="mt-0.5 size-8 shrink-0" />
          <span>{error}</span>
        </p>
      )}
    </div>
  );
});

export default TextField;

/** A problem with the whole form (not one field), announced when it appears. */
export function FormError({ children }) {
  if (!children) return null;
  return (
    <div role="alert" className="flex items-start gap-4 rounded-control border-4 border-ink bg-ground-deep p-5">
      <AlertIcon className="mt-0.5 size-9 shrink-0" />
      <p className="text-lead font-bold [text-wrap:pretty]">{children}</p>
    </div>
  );
}

/** A calm, non-error message (e.g. "You were signed out..."). */
export function Notice({ children }) {
  if (!children) return null;
  return (
    <div role="status" className="rounded-control border-4 border-mint bg-mint-pale p-5">
      <p className="text-lead font-bold text-ink [text-wrap:pretty]">{children}</p>
    </div>
  );
}
