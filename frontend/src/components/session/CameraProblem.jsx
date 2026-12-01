import { useEffect, useRef } from "react";
import Button from "@/components/ui/Button.jsx";
import PageTitle from "@/components/ui/PageTitle.jsx";
import { BackButton } from "@/components/session/BackButton.jsx";

const PROBLEMS = {
  denied: {
    title: "The camera is blocked",
    steps: [
      "Click the camera symbol at the top of the browser, next to the web address.",
      "Choose “Allow”.",
      "Press “Try again”.",
    ],
  },
  notfound: {
    title: "We could not find a camera",
    steps: ["Check that your camera is plugged in, or that your laptop has one.", "Press “Try again”."],
  },
  inuse: {
    title: "Another app is using the camera",
    steps: ["Close Zoom, FaceTime, Teams or any other video app.", "Press “Try again”."],
  },
  lost: {
    title: "The camera stopped",
    steps: ["Check that the camera is still plugged in.", "Press “Try again”."],
  },
  model: {
    title: "Body tracking did not load",
    steps: ["Check that your internet is on.", "Press “Try again”."],
  },
  graphics: {
    title: "Body tracking is unavailable in this browser",
    steps: ["Open your browser settings and turn on graphics acceleration.",
      "Close and reopen the browser, then try again.",
      "If it still does not work, try Chrome or Edge, or use tap-to-count."],
  },
  tracking: {
    title: "Body tracking stopped",
    steps: ["Press “Try again” to restart body tracking.",
      "If it stops again, turn on graphics acceleration in your browser settings and restart the browser.",
      "You can also use tap-to-count."],
  },
  unsupported: {
    title: "This browser cannot use the camera",
    steps: ["Open MoveMint in Chrome, Edge or Safari instead."],
  },
  unknown: {
    title: "The camera did not start",
    steps: ["Press “Try again”.", "If it still does not work, ask someone to help, or use tap-to-count."],
  },
};

export function CameraProblem({ problem, onRetry, onManual, onBack, leaveLabel }) {
  const { title, steps } = PROBLEMS[problem] ?? PROBLEMS.unknown;
  const canRetry = problem !== "unsupported";
  const headingRef = useRef(null);
  useEffect(() => headingRef.current?.focus(), []);

  return (
    <section role="alert" aria-labelledby="problem-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <PageTitle
        id="problem-heading"
        ref={headingRef}
        tabIndex={-1} className="[text-wrap:balance]"
      >
        {title}
      </PageTitle>
      <ol className="flex flex-col gap-4">
        {steps.map((text, index) => (
          <li key={text} className="flex items-start gap-4 text-lead">
            <span
              aria-hidden="true"
              className="tabular flex size-12 shrink-0 items-center justify-center rounded-full bg-mint-pale font-bold text-mint"
            >
              {index + 1}
            </span>
            <span className="pt-1.5 [text-wrap:pretty]">{text}</span>
          </li>
        ))}
      </ol>
      {!leaveLabel && (
        <p className="text-body text-ink-soft">You can also exercise without the camera and count by tapping.</p>
      )}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        {canRetry && (
          <Button size="hero" onClick={onRetry} className="sm:min-w-[20rem]">
            Try again
          </Button>
        )}
        <div className="flex flex-wrap gap-4">
          <Button variant={canRetry ? "secondary" : "primary"} size={canRetry ? "large" : "hero"} onClick={onManual}>
            {leaveLabel ?? "Use tap-to-count instead"}
          </Button>
          <BackButton onBack={onBack} />
        </div>
      </div>
    </section>
  );
}
