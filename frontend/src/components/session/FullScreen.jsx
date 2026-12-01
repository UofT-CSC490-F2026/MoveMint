import CameraView from "@/components/session/CameraView.jsx";
import { AlertIcon, CameraIcon, CheckIcon, RaiseHandIcon } from "@/components/ui/Icons.jsx";

/**
 * The camera screens (Find your spot and the camera exercise): the camera fills the window, showing the
 * whole picture (never cropped), and everything else sits in the four corners, where the body never is:
 * the head is at the top middle and the feet at the bottom middle. Corner cards are solid (never
 * see-through) so they keep their contrast over any room, and they are sized by the window's height, so
 * they read from 2 to 3 metres on any laptop whatever the text-size setting. Setup asks for the hips near the
 * middle (lib/pose/framing.js), and captions are kept short (lib/onScreen.js), so the cards stay clear of the body.
 */
export function FullScreen({ camera, guide = false, good = false, children }) {
  return (
    <div className="relative min-h-0 flex-1 overflow-hidden rounded-control bg-ink">
      <CameraView camera={camera} guide={guide} good={good} fill badge={false} className="absolute inset-0 size-full" />
      {children}
    </div>
  );
}

const PLACES = {
  "top-left": "left-4 top-4 max-w-[40%]",
  "top-right": "right-4 top-4 max-w-[32%]", // never wide enough to reach the head, top middle
  "bottom-left": "bottom-4 left-4 max-w-[34%]",
  "bottom-right": "bottom-4 right-4 max-w-[30%]",
};

/** A spot in one corner. card: a solid ground card with a border (buttons sit in the corner bare). */
export function Corner({ at, card = true, className = "", children, ...props }) {
  const look = card ? "rounded-control border-4 border-ink bg-ground px-5 py-4 text-ink" : "";
  return (
    <div className={`absolute ${PLACES[at]} ${look} ${className}`} {...props}>
      {children}
    </div>
  );
}

export const CAPTION_TEXT =
  "text-[clamp(2.25rem,7vh,4.5rem)] font-bold leading-[1.05] tracking-[-0.02em] [text-wrap:balance]";

/**
 * The one message (put it in the top-left Corner): Good (tick, mint card) or Adjust (alert, outlined
 * card), the shape and the word as well as the colour; "none" for a plain instruction. live: "polite" or
 * "assertive" (safety), or left out when another region already speaks.
 */
export function Caption({ tone = "adjust", live, children }) {
  const good = tone === "good";
  const icon = "size-[clamp(2.5rem,7vh,4.5rem)] shrink-0";
  return (
    <div
      aria-live={live}
      className={[
        "flex items-center gap-4 rounded-control border-4 px-5 py-4",
        good ? "border-mint bg-mint text-ground" : "border-ink bg-ground text-ink",
      ].join(" ")}
    >
      {tone === "none" ? null : good ? <CheckIcon className={icon} /> : <AlertIcon className={icon} />}
      <p className={CAPTION_TEXT}>
        {tone !== "none" && <span className="sr-only">{good ? "Good: " : "Adjust: "}</span>}
        {children}
      </p>
    </div>
  );
}

/**
 * Bottom right on the exercise: how to stop hands-free, and that the camera is on, with a one-press way to
 * turn it off (onCameraOff: carry on by tapping instead).
 */
export function StopSign({ onCameraOff }) {
  return (
    <Corner at="bottom-right" className="flex flex-col gap-2">
      <p className="flex items-center gap-3 text-[clamp(1.75rem,5.5vh,3.25rem)] font-bold leading-none">
        <RaiseHandIcon both className="size-[clamp(3rem,9vh,5.5rem)] shrink-0" />
        <span aria-hidden="true">Raise both hands to stop</span>
        <span className="sr-only">To stop, raise both hands above your head.</span>
      </p>
      <CameraOn />
      {onCameraOff && (
        <button
          type="button"
          onClick={onCameraOff}
          className="min-h-12 self-start text-body font-bold text-ink underline underline-offset-4"
        >
          Turn camera off
        </button>
      )}
    </Corner>
  );
}

/** "Camera on", always somewhere on a camera screen. */
export function CameraOn() {
  return (
    <p className="flex items-center gap-2 text-body font-bold text-ink-soft">
      <CameraIcon className="size-6 shrink-0" />
      Camera on
    </p>
  );
}

/**
 * Bottom left on the exercise: the count, "of 10" and a dot for each one (filled as they are counted).
 * Before the first one it says what there is to do, never a big zero. Each new count flashes the card.
 */
export function RepCount({ reps, total }) {
  return (
    <Corner at="bottom-left" key={reps} className={`border-mint! px-6 ${reps > 0 ? "count-flash" : ""}`}>
      <p className="tabular flex flex-wrap items-baseline gap-x-3 leading-[0.9]">
        {reps === 0 ? (
          <span className="text-[clamp(3rem,10vh,6rem)] font-bold text-mint">{total} to do</span>
        ) : (
          <>
            <span className="count-pulse text-[clamp(6rem,26vh,14rem)] font-bold tracking-[-0.03em] text-mint">
              {reps}
            </span>
            <span className="text-[clamp(2rem,7vh,4rem)] font-bold">of {total}</span>
          </>
        )}
      </p>
      <p className="sr-only" aria-live="polite">
        {reps} of {total}
      </p>
      {total <= 20 && (
        <ol aria-hidden="true" className="mt-3 flex flex-wrap gap-[clamp(0.25rem,0.6vw,0.5rem)]">
          {Array.from({ length: total }, (_, i) => (
            <li
              key={i}
              className={`h-[clamp(1rem,2.6vh,1.75rem)] w-[clamp(1rem,2vw,1.75rem)] rounded-full border-4 border-mint ${i < reps ? "bg-mint" : "bg-ground"}`}
            />
          ))}
        </ol>
      )}
    </Corner>
  );
}

/** Bottom left before counting: a big number counting in, or the standing-still check. */
export function BigNumberCard({ label, children }) {
  return (
    <Corner at="bottom-left" className="border-mint! px-6">
      <p className="text-[clamp(1.75rem,5vh,3rem)] font-bold">{label}</p>
      {children}
    </Corner>
  );
}
