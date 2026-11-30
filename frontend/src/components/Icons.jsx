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

export function CalendarIcon(props) {
  // a page of a wall calendar, with its two rings and one day marked
  return (
    <svg {...base} {...props}>
      <rect x="5" y="7" width="22" height="20" rx="3" />
      <path d="M5 13h22M11 4v5M21 4v5" />
      <circle cx="16" cy="20" r="2.5" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function TrendUpIcon(props) {
  // a line climbing to the right, with an arrow head: "getting better" (always shown with words)
  return (
    <svg {...base} {...props}>
      <path d="M4 24l8-8 5 5 11-11M20 10h8v8" />
    </svg>
  );
}

export function AlertIcon(props) {
  // a ring with an exclamation mark: "something needs fixing" (always shown with words)
  return (
    <svg {...base} {...props}>
      <circle cx="16" cy="16" r="12.5" />
      <path d="M16 9v8.5" />
      <circle cx="16" cy="22.5" r="2" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function PeopleIcon(props) {
  // two heads and shoulders: a list of patients
  return (
    <svg {...base} {...props}>
      <circle cx="11" cy="11" r="4" fill="currentColor" stroke="none" />
      <circle cx="22" cy="12" r="3.5" fill="currentColor" stroke="none" />
      <path d="M4 26c0-4 3-7 7-7s7 3 7 7M18 25c.5-3 2.5-5.5 5-5.5s4.5 2.5 5 5.5" />
    </svg>
  );
}

export function TeamIcon(props) {
  // three heads side by side, the middle one in front: the clinic's team
  return (
    <svg {...base} {...props}>
      <circle cx="16" cy="10" r="4" fill="currentColor" stroke="none" />
      <circle cx="7" cy="13" r="3" fill="currentColor" stroke="none" />
      <circle cx="25" cy="13" r="3" fill="currentColor" stroke="none" />
      <path d="M9 27c0-4 3-7 7-7s7 3 7 7M2 26c.4-3 2.3-5 5-5M30 26c-.4-3-2.3-5-5-5" />
    </svg>
  );
}

export function TicketIcon(props) {
  // a ticket with a notch: a referral code
  return (
    <svg {...base} {...props}>
      <path d="M4 9h24v5a2.5 2.5 0 0 0 0 4v5H4v-5a2.5 2.5 0 0 0 0-4z" />
      <path d="M12 13h8M12 19h5" />
    </svg>
  );
}

export function MailIcon(props) {
  // an envelope: a code or an invitation sent by email
  return (
    <svg {...base} {...props}>
      <rect x="3" y="7" width="26" height="18" rx="3" />
      <path d="M4 9l12 9 12-9" />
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

// Exercise controls and feelings

export function PauseIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M11 7v18M21 7v18" strokeWidth="5" />
    </svg>
  );
}

export function PlayIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M10 6l16 10-16 10z" fill="currentColor" />
    </svg>
  );
}

export function StopIcon(props) {
  return (
    <svg {...base} {...props}>
      <rect x="7" y="7" width="18" height="18" rx="2.5" fill="currentColor" />
    </svg>
  );
}

export function PlusIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M16 6v20M6 16h20" strokeWidth="4.5" />
    </svg>
  );
}

export function MinusIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M6 16h20" strokeWidth="4.5" />
    </svg>
  );
}

export function FeelEasyIcon(props) {
  return (
    <svg {...base} {...props}>
      <circle cx="16" cy="16" r="13" />
      <circle cx="11.5" cy="13" r="1.9" fill="currentColor" stroke="none" />
      <circle cx="20.5" cy="13" r="1.9" fill="currentColor" stroke="none" />
      <path d="M10 19c3.5 4 8.5 4 12 0" />
    </svg>
  );
}

export function FeelRightIcon(props) {
  return (
    <svg {...base} {...props}>
      <circle cx="16" cy="16" r="13" />
      <circle cx="11.5" cy="13" r="1.9" fill="currentColor" stroke="none" />
      <circle cx="20.5" cy="13" r="1.9" fill="currentColor" stroke="none" />
      <path d="M10.5 20.5h11" />
    </svg>
  );
}

export function FeelHardIcon(props) {
  return (
    <svg {...base} {...props}>
      <circle cx="16" cy="16" r="13" />
      <path d="M9.5 12.5l3.5 1.5M22.5 12.5l-3.5 1.5" />
      <path d="M10 22l3-2.5 3 2.5 3-2.5 3 2.5" />
    </svg>
  );
}

export function SettingsIcon(props) {
  // three sliders: settings you can adjust
  return (
    <svg {...base} {...props}>
      <path d="M5 8h22M5 16h22M5 24h22" />
      <circle cx="11" cy="8" r="3.5" fill="currentColor" />
      <circle cx="21" cy="16" r="3.5" fill="currentColor" />
      <circle cx="13" cy="24" r="3.5" fill="currentColor" />
    </svg>
  );
}

export function RaiseHandIcon({ both = false, ...props }) {
  // One raised arm means ready between sets; both raised arms mean stop.
  return (
    <svg {...base} strokeWidth={3} {...props}>
      <circle cx="14" cy="7" r="3.2" fill="currentColor" stroke="none" />
      <path d={`M14 12v9M14 21l-4 8M14 21l4 8${both ? "M14 13L7 3" : "M14 14l-5 5"}M14 13l7-10`} />
    </svg>
  );
}
