import { useEffect, useRef } from "react";
import { CheckIcon } from "../Icons.jsx";

export const LAYOUT_LABELS = {
  side: { label: "Side by side", detail: "Your camera next to big numbers" },
  big: { label: "Big camera", detail: "Your camera across the screen, the count below" },
  mirror: { label: "Mirror", detail: "Your camera fills the screen, like a mirror" },
};
export const LAYOUT_ORDER = ["side", "big", "mirror"];

/** A small drawing of a layout: the dark block is the camera, the light ones the count and message. */
export function LayoutPicture({ layout, className = "" }) {
  const camera = "rounded-[0.2rem] bg-ink";
  const info = "rounded-[0.2rem] border-2 border-mint bg-ground";
  return (
    <span aria-hidden="true" className={`relative flex shrink-0 gap-1 rounded-marker border-2 border-ink-soft bg-ground-deep p-1 ${className}`}>
      {layout === "side" && (
        <>
          <span className={`${camera} flex-[3]`} />
          <span className={`${info} flex-1`} />
        </>
      )}
      {layout === "big" && (
        <span className="flex flex-1 flex-col gap-1">
          <span className={`${camera} flex-[4]`} />
          <span className={`${info} flex-1`} />
        </span>
      )}
      {layout === "mirror" && (
        <span className={`${camera} relative flex-1`}>
          <span className={`${info} absolute bottom-1 left-1 h-1/4 w-1/4`} />
          <span className={`${info} absolute bottom-1 left-[calc(25%+0.5rem)] right-1 h-1/4`} />
        </span>
      )}
    </span>
  );
}

/**
 * During the camera exercise: three large buttons to change the view, the one in use marked with a tick
 * (never colour alone). Nothing pauses or restarts; only the screen layout changes.
 * focusCurrent: the view was just changed and this switch is new on screen, so focus moves to the button
 * in use (where it was pressed), not back to the top of the page.
 */
export function CameraLayoutSwitch({ layout, onChange, focusCurrent = false, className = "" }) {
  const current = useRef(null);
  useEffect(() => {
    if (focusCurrent) current.current?.focus();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- only when it first appears
  return (
    <div role="group" aria-label="Camera view" className={`flex flex-wrap gap-2 ${className}`}>
      {LAYOUT_ORDER.map((value) => {
        const on = value === layout;
        return (
          <button
            key={value}
            ref={on ? current : undefined}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(value)}
            className={[
              "inline-flex min-h-16 items-center gap-3 rounded-control border-4 px-4 text-body font-bold",
              on ? "border-mint bg-mint-pale text-ink" : "border-ink bg-ground text-ink hover:bg-ground-deep",
            ].join(" ")}
          >
            <LayoutPicture layout={value} className="h-8 w-12" />
            {LAYOUT_LABELS[value].label}
            {on && <CheckIcon className="size-6 text-mint" />}
          </button>
        );
      })}
    </div>
  );
}
