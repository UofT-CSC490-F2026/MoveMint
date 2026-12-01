// Exercise pictograms: bold geometric figures in one consistent weight (heavy round strokes,
// solid heads), drawn on a 64-unit grid. Add one entry per exercise in exercises/, keyed by its id;
// until it has one, the exercise shows a plain standing figure.
const FIGURES = {
  sit_to_stand: (
    <>
      {/* chair */}
      <path d="M10 14v44M10 38h16M24 38v20" />
      {/* person rising, leaning forward */}
      <circle cx="42" cy="11" r="6.5" stroke="none" fill="currentColor" />
      <path d="M40 21l-3 18" strokeWidth="9" />
      <path d="M39 26l12 5" />
      <path d="M37 39l-1 19M38 39l7 19" />
    </>
  ),
  arm_abduction: (
    <>
      {/* facing us: one arm down, the other lifted straight out to shoulder height */}
      <circle cx="28" cy="10" r="6.5" stroke="none" fill="currentColor" />
      <path d="M28 20v19" strokeWidth="9" />
      <path d="M26 25l-11 11" />
      <path d="M30 25h16" />
      <path d="M26 39l-3 19M30 39l3 19" />
    </>
  ),
  side_leg_raise: (
    <>
      {/* chair with its back toward the person: back post, seat and far leg */}
      <path d="M22 24v34M8 40h14M8 40v18" />
      {/* facing us, a hand on the chair back: one leg straight, the other lifted out to the side */}
      <circle cx="34" cy="10" r="6.5" stroke="none" fill="currentColor" />
      <path d="M34 20v19" strokeWidth="9" />
      <path d="M33 25l-11-1" />
      <path d="M36 25l8 9" />
      <path d="M33 39v19" />
      <path d="M36 39l18 12" />
    </>
  ),
};

// A plain standing figure, for exercises without their own drawing yet.
const FALLBACK = (
  <>
    <circle cx="32" cy="10" r="5" fill="currentColor" stroke="none" />
    <path d="M32 19v20M32 39l-7 17M32 39l7 17M20 30l12-7 12 7" />
  </>
);

export default function Pictogram({ name, className = "", title }) {
  const figure = FIGURES[name] ?? FALLBACK;
  return (
    <svg
      viewBox="0 0 64 64"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeWidth="6"
      strokeLinecap="round"
      strokeLinejoin="round"
      role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true}
    >
      {title && <title>{title}</title>}
      {figure}
    </svg>
  );
}
