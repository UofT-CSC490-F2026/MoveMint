// Interface icons in the same geometric language as the pictograms (solid shapes, round strokes).
const base = {
  viewBox: "0 0 32 32",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 3.5,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  "aria-hidden": true,
};

export function TodayIcon(props) {
  // a route stop: ring with a solid centre on a line
  return (
    <svg {...base} {...props}>
      <path d="M3 16h5M24 16h5" />
      <circle cx="16" cy="16" r="8" />
      <circle cx="16" cy="16" r="3" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function ProgressIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M6 27V19M16 27V12M26 27V5" strokeWidth="5" />
    </svg>
  );
}

export function HelpIcon(props) {
  return (
    <svg {...base} {...props}>
      <circle cx="16" cy="16" r="13" />
      <path d="M12 12.5a4 4 0 1 1 5.5 3.7c-1 .4-1.5 1.2-1.5 2.3v.5" />
      <circle cx="16" cy="23.5" r="1.9" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function ArrowIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M5 16h21M18 8l8 8-8 8" />
    </svg>
  );
}

export function CheckIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M7 16.5l6 6L25 10" />
    </svg>
  );
}
