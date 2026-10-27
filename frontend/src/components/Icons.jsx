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

// Safety check items

export function ClearSpaceIcon(props) {
  // an open floor area: four corners with a person-sized space in the middle
  return (
    <svg {...base} {...props}>
      <path d="M4 11V4h7M21 4h7v7M28 21v7h-7M11 28H4v-7" />
      <circle cx="16" cy="16" r="3.5" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function ChairIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M9 4v24M9 17h14v11" strokeWidth="4" />
    </svg>
  );
}

export function ShoeIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M4 25v-12l7 3c4 1.5 8 3 12 3.5 3 .5 5 2 5 4.5v1H4z" />
    </svg>
  );
}

export function PhoneIcon(props) {
  return (
    <svg {...base} {...props}>
      <rect x="9" y="3" width="14" height="26" rx="3" />
      <circle cx="16" cy="24" r="1.9" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function SpeakerIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M4 12h5l7-6v20l-7-6H4z" fill="currentColor" />
      <path d="M21 11.5a6.5 6.5 0 0 1 0 9M25 7.5a12 12 0 0 1 0 17" />
    </svg>
  );
}

// Camera step

export function CameraIcon(props) {
  return (
    <svg {...base} {...props}>
      <rect x="3" y="9" width="18" height="15" rx="3" />
      <path d="M21 14.5l8-4.5v12l-8-4.5z" fill="currentColor" />
    </svg>
  );
}

export function LockIcon(props) {
  return (
    <svg {...base} {...props}>
      <rect x="6" y="14" width="20" height="14" rx="3" fill="currentColor" />
      <path d="M10.5 14v-3.5a5.5 5.5 0 0 1 11 0V14" />
    </svg>
  );
}

export function SoundOffIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M4 12h5l7-6v20l-7-6H4z" fill="currentColor" />
      <path d="M21 12l7 8M28 12l-7 8" />
    </svg>
  );
}
