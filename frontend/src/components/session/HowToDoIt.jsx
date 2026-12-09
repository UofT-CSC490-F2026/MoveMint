import { useState } from "react";
import Button from "@/components/ui/Button.jsx";
import PageTitle from "@/components/ui/PageTitle.jsx";
import ReadAloudButton from "@/components/session/ReadAloudButton.jsx";
import { BackButton } from "@/components/session/BackButton.jsx";
import { ArrowIcon, PauseIcon, PlayIcon } from "@/components/ui/Icons.jsx";
import { demoFor } from "@/data/exercises.js";
import { instructionsLine } from "@/lib/speech/spokenLines.js";
import { DEMO_SELF_BASELINE } from "@/config.js";

/**
 * "How to do it": a looping picture of the movement for their position and side, the instructions, and
 * "I'm ready". Shown after the safety check, and again before the second side's first set. exercise is
 * already worded for their position (data/exercises.js inPosition).
 *
 * The picture loops, so it has Pause (WCAG 2.2.2), and shows a still frame instead when the device asks
 * for reduced motion. It is a mirror image of the patient, like the camera view that comes next.
 */
export default function HowToDoIt({ exercise, position, side, stepLabel, onReady, onBack }) {
  const demo = demoFor(exercise, position, side);
  const [playing, setPlaying] = useState(true);
  const sideName = side && `Your ${side} ${exercise.bodyArea === "upper" ? "arm" : "leg"}`;

  return (
    <section aria-labelledby="howto-heading" className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
        <header>
          <PageTitle id="howto-heading">How to do it</PageTitle>
          <p className="mt-2 text-lead text-ink-soft">
            {exercise.name} · {stepLabel}
          </p>
        </header>
        <ReadAloudButton text={instructionsLine(exercise, side)} />
      </div>

      <div className="grid items-center gap-6 lg:grid-cols-2 lg:gap-12">
        {demo && (
          <figure className="m-0 flex flex-col items-center gap-3">
            <div className="w-full max-w-md rounded-control border-4 border-ink bg-white">
              <picture>
                <source srcSet={demo.still} media="(prefers-reduced-motion: reduce)" />
                <img
                  src={playing ? demo.src : demo.still}
                  alt={demo.alt}
                  width="640"
                  height="640"
                  className="mx-auto aspect-square max-h-[42vh] w-full object-contain"
                />
              </picture>
            </div>
            <Button variant="secondary" onClick={() => setPlaying(!playing)} className="motion-reduce:hidden">
              {playing ? <PauseIcon className="size-8" /> : <PlayIcon className="size-8" />}
              {playing ? "Pause the picture" : "Play the picture"}
            </Button>
          </figure>
        )}
        <div className="flex flex-col gap-4">
          {sideName && <p className="text-display font-bold text-ink">{sideName}</p>}
          <p className="text-lead [text-wrap:pretty]">{exercise.instructions}</p>
          <p className="text-body text-ink-soft [text-wrap:pretty]">
            Move slowly, and only as far as feels comfortable.
          </p>
          {DEMO_SELF_BASELINE && exercise.camera && (
            <p className="text-lead">
              Your first 3 camera repetitions set your baseline. After that, we’ll count repetitions toward your target.
            </p>
          )}
        </div>
      </div>

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button size="hero" onClick={onReady} className="justify-between! sm:min-w-[22rem]">
          <span>I’m ready</span>
          <ArrowIcon className="size-10 shrink-0" />
        </Button>
        <BackButton onBack={onBack} />
      </div>
    </section>
  );
}
