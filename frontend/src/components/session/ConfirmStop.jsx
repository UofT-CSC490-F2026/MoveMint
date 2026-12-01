import { useEffect, useRef } from "react";
import Button from "@/components/ui/Button.jsx";
import { PlayIcon, StopIcon } from "@/components/ui/Icons.jsx";

export function ConfirmStop({ onStop, onKeepGoing }) {
  const ref = useRef(null);
  useEffect(() => ref.current?.focus(), []);
  return (
    // Same calm panel as Paused: the question, what each answer means, and two equal-sized choices.
    <div
      role="alertdialog"
      aria-labelledby="stop-title"
      aria-describedby="stop-text"
      className="flex min-h-0 flex-1 flex-col gap-6 rounded-control bg-ground-deep p-6 sm:p-10"
    >
      <div className="flex flex-1 flex-col justify-center gap-8">
        <header className="flex flex-wrap items-center gap-x-6 gap-y-4">
          <span
            aria-hidden="true"
            className="grid size-24 shrink-0 place-items-center rounded-full bg-ground text-vermilion sm:size-28"
          >
            <StopIcon className="size-12 sm:size-14" />
          </span>
          <div>
            <p id="stop-title" className="text-signage font-bold tracking-[-0.03em]">
              Stop this exercise?
            </p>
            <p id="stop-text" className="mt-2 text-lead text-ink-soft [text-wrap:pretty]">
              What you have done so far is saved.
            </p>
          </div>
        </header>
      </div>

      {/* Each choice once: the button, with one line under it saying what happens. */}
      <div className="grid gap-6 sm:grid-cols-2">
        <div className="flex flex-col gap-3">
          <Button
            ref={ref}
            variant="secondary"
            size="hero"
            onClick={onKeepGoing}
            aria-describedby="keep-going-text"
            className="w-full"
          >
            <PlayIcon className="size-9 shrink-0" />
            Keep going
          </Button>
          <p id="keep-going-text" className="text-body text-ink-soft [text-wrap:pretty]">
            Go back to where you left off.
          </p>
        </div>
        <div className="flex flex-col gap-3">
          <Button variant="danger" size="hero" onClick={onStop} aria-describedby="yes-stop-text" className="w-full">
            <StopIcon className="size-8" />
            Yes, stop
          </Button>
          <p id="yes-stop-text" className="text-body text-ink-soft [text-wrap:pretty]">
            See a summary of what you did.
          </p>
        </div>
      </div>
    </div>
  );
}
