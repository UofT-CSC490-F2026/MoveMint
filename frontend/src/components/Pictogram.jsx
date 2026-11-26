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
  calf_raise: (
    <>
      {/* chair back held for balance */}
      <path d="M10 18v40M10 18h9" />
      <circle cx="36" cy="9" r="6.5" stroke="none" fill="currentColor" />
      <path d="M36 19v19" strokeWidth="9" />
      <path d="M35 24l-15 2" />
      <path d="M34 38v14M38 38v14" />
      {/* up on tiptoe: heels lifted, an upward arrow beside the feet */}
      <path d="M34 52l2 5M38 52l2 5" strokeWidth="5" />
      <path d="M52 56V40M46 46l6-6 6 6" strokeWidth="4.5" />
    </>
  ),
  one_leg_stand: (
    <>
      {/* chair back for support */}
      <path d="M10 18v40M10 18h9" />
      <circle cx="36" cy="10" r="6.5" stroke="none" fill="currentColor" />
      <path d="M36 20v19" strokeWidth="9" />
      <path d="M35 25l-15 2" />
      <path d="M35 39v19" />
      <path d="M38 39l9 5-1 10" />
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
