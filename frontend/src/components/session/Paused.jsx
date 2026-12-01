import { useEffect, useRef } from "react";
import Button from "@/components/ui/Button.jsx";
import { AlertIcon, ArrowIcon, ChairIcon, CheckIcon, PauseIcon, PlayIcon } from "@/components/ui/Icons.jsx";

export function Paused({ kind, onCarryOn }) {
  const ref = useRef(null);
  useEffect(() => ref.current?.focus(), []);
  const tips = [
    { Icon: ChairIcon, title: "Rest", text: "Sit down if you need to. There is no rush." },
    kind === "hold"
      ? { Icon: ArrowIcon, title: "A fresh start", text: "When you carry on, this side starts again." }
      : { Icon: CheckIcon, title: "Your count is kept", text: "Nothing is lost while you rest." },
    { Icon: AlertIcon, title: "Not feeling well?", text: "Press “I feel unwell” at the top of the screen." },
  ];
  return (
    // Fills the space under the session bar: a calm panel with what to do now, and one big way back.
    <div className="flex min-h-0 flex-1 flex-col gap-6 rounded-control bg-ground-deep p-6 sm:p-10">
      <div className="flex flex-1 flex-col justify-center gap-8">
        <header className="flex flex-wrap items-center gap-x-6 gap-y-4">
          <span
            aria-hidden="true"
            className="grid size-24 shrink-0 place-items-center rounded-full bg-mint-pale text-mint sm:size-28"
          >
            <PauseIcon className="size-12 sm:size-14" />
          </span>
          <div>
            <p aria-live="polite" className="text-signage font-bold tracking-[-0.03em]">
              Paused
            </p>
            <p className="mt-2 text-lead text-ink-soft [text-wrap:pretty]">
              Take your time. Carry on when you feel ready.
            </p>
          </div>
        </header>

        <ul className="grid gap-4 md:grid-cols-3">
          {tips.map(({ Icon, title, text }) => (
            <li key={title} className="flex items-start gap-4 rounded-control border-4 border-ink/15 bg-ground p-5">
              <Icon aria-hidden="true" className="size-10 shrink-0 text-mint" />
              <div>
                <p className="text-lead font-bold">{title}</p>
                <p className="mt-1 text-body text-ink-soft [text-wrap:pretty]">{text}</p>
              </div>
            </li>
          ))}
        </ul>
      </div>

      <Button ref={ref} size="hero" onClick={onCarryOn} className="w-full">
        <PlayIcon className="size-9 shrink-0" />
        <span>Carry on</span>
      </Button>
    </div>
  );
}
