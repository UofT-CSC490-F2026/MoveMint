import { createContext, useContext, useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext.jsx";
import {
  HelpIcon,
  PeopleIcon,
  ProgressIcon,
  SettingsIcon,
  TeamIcon,
  TicketIcon,
  TodayIcon,
} from "@/components/ui/Icons.jsx";
import Logo from "@/components/ui/Logo.jsx";
import SignOutConfirm from "@/components/settings/SignOutConfirm.jsx";

const NAVS = {
  patient: [
    { to: "/", label: "Today", Icon: TodayIcon, end: true },
    { to: "/progress", label: "Progress", Icon: ProgressIcon },
    { to: "/settings", label: "Settings", Icon: SettingsIcon },
    { to: "/help", label: "Help", Icon: HelpIcon },
  ],
  clinician: [
    { to: "/clinician/patients", label: "Patients", Icon: PeopleIcon },
    { to: "/clinician/codes", label: "Referral codes", Icon: TicketIcon },
    { to: "/settings", label: "Settings", Icon: SettingsIcon },
    { to: "/help", label: "Help", Icon: HelpIcon },
  ],
};
// Heads of a clinic also manage its team.
NAVS.head = [
  ...NAVS.clinician.slice(0, 2),
  { to: "/clinician/team", label: "Team", Icon: TeamIcon },
  ...NAVS.clinician.slice(2),
];

// Where the logo and name lead when signed in: each audience's home page.
const HOMES = { patient: "/", clinician: "/clinician/patients", head: "/clinician/patients" };

function Wordmark({ compact = false }) {
  return (
    <span className="flex items-center gap-3">
      <Logo className={compact ? "size-10" : "size-14"} />
      <span className={`${compact ? "text-lead" : "text-title"} font-bold tracking-[-0.01em]`}>MoveMint</span>
    </span>
  );
}

/** Laptops: the same four destinations sit in the header bar, like a line's stop list. Below 1024px
 * four labels don't fit beside the wordmark, so tablets use the bottom bar like phones.
 * compact (clinicians): a 48px-tall item with 18px labels, in a 64px bar. */
function TopNav({ items, compact = false, helpFrom }) {
  return (
    <nav aria-label="Main" className="hidden lg:block">
      <ul className="flex items-center gap-2">
        {items.map(({ to, label, Icon, end }) => (
          <li key={to}>
            <NavLink
              to={to}
              end={end}
              state={to === "/help" ? { from: helpFrom } : undefined}
              className={({ isActive }) =>
                [
                  compact
                    ? "flex h-12 items-center gap-2 rounded-control px-4 text-lg font-bold no-underline transition-[background-color]"
                    : "flex h-16 items-center gap-3 rounded-control px-5 text-lead font-bold no-underline transition-[background-color]",
                  isActive ? "bg-ground text-mint" : "text-ground hover:bg-mint-deep",
                ].join(" ")
              }
            >
              <Icon className={compact ? "size-6" : "size-8"} />
              {label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** Phones and tablets: the same destinations as a fixed bottom bar (five for heads: Team too). */
function BottomNav({ items, helpFrom }) {
  return (
    // On short screens (e.g. 200% zoom on a laptop) the bar joins the page flow so it never covers half the view.
    <nav
      aria-label="Main"
      className="fixed inset-x-0 bottom-0 z-10 border-t-2 border-ink/15 bg-ground lg:hidden print:hidden [@media(max-height:540px)]:static"
    >
      <ul className="grid h-24" style={{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))` }}>
        {items.map(({ to, label, Icon, end }) => (
          <li key={to} className="flex">
            <NavLink
              to={to}
              end={end}
              state={to === "/help" ? { from: helpFrom } : undefined}
              className={({ isActive }) =>
                [
                  "relative flex flex-1 flex-col items-center justify-center gap-1 text-center text-lg font-bold leading-tight no-underline",
                  isActive ? "text-mint" : "text-ink-soft",
                ].join(" ")
              }
            >
              {({ isActive }) => (
                <>
                  <span
                    aria-hidden="true"
                    className={`absolute inset-x-5 top-0 h-2 rounded-b-md ${isActive ? "bg-mint" : "bg-transparent"}`}
                  />
                  <Icon className="size-8" />
                  <span>{label}</span>
                </>
              )}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** Asks before signing out, so a stray click on a shared computer doesn't end the session.
 * Patients get the larger header button and their large, plain-words confirmation. */
function SignOutButton({ audience }) {
  const clinician = audience === "clinician";
  const { signOut } = useAuth();
  const [confirming, setConfirming] = useState(false);
  return (
    <>
      <button
        type="button"
        onClick={() => setConfirming(true)}
        className={[
          "flex shrink-0 items-center whitespace-nowrap rounded-control border-2 border-ground font-bold text-ground hover:bg-mint-deep",
          clinician ? "h-12 px-4 text-lg" : "min-h-14 px-5 text-lead",
        ].join(" ")}
      >
        Sign out
      </button>
      {confirming && (
        <SignOutConfirm audience={audience} onCancel={() => setConfirming(false)} onConfirm={() => signOut()} />
      )}
    </>
  );
}

const FullScreenContext = createContext(() => {});

/**
 * For screens that need the whole window, such as the live camera: while the calling component is
 * shown, the header and nav are hidden. That screen must offer its own way to Help.
 */
export function useFullScreenLayout() {
  const setFullScreen = useContext(FullScreenContext);
  useEffect(() => {
    setFullScreen(true);
    return () => setFullScreen(false);
  }, [setFullScreen]);
}

/**
 * nav = "patient" | "clinician" | "head" | false. false (signed out): the header shows only the logo and Help.
 * The header and nav never print (the referral-code handout prints on its own).
 */
export default function AppShell({ children, nav = "patient" }) {
  const items = nav ? NAVS[nav] : null;
  const [fullScreen, setFullScreen] = useState(false);
  // Clinicians triage tables on desktops: a wider page and a compact header. Patients keep the large one.
  const clinician = nav === "clinician" || nav === "head";
  const width = clinician ? "max-w-7xl" : "max-w-6xl";
  // Help tailors itself to the page it was opened from (signed out: Welcome or Sign in) and goes back there.
  const location = useLocation();
  const helpFrom = location.pathname === "/help" ? location.state?.from : location.pathname + location.search;
  return (
    <FullScreenContext.Provider value={setFullScreen}>
      {/* data-audience lets index.css give clinician screens a lighter focus ring than the patient app. */}
      <div
        data-audience={clinician ? "clinician" : undefined}
        className={`flex flex-col ${fullScreen ? "h-dvh" : "min-h-dvh"}`}
      >
        <a
          href="#main"
          className="sr-only z-50 rounded-control bg-ink px-6 py-4 text-ground focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
        >
          Skip to main content
        </a>

        {!fullScreen && (
          <header className="on-mint bg-mint text-ground print:hidden">
            <div
              className={`mx-auto flex ${clinician ? "h-16" : "h-24"} w-full ${width} items-center justify-between gap-6 px-6 sm:px-10`}
            >
              {nav ? (
                <Link
                  to={HOMES[nav]}
                  aria-label="MoveMint home"
                  className="-mx-2 rounded-control px-2 py-1 text-ground no-underline hover:bg-mint-deep"
                >
                  <Wordmark compact={clinician} />
                </Link>
              ) : (
                <Wordmark compact={clinician} />
              )}
              <div className="flex items-center gap-4">
                {items && <TopNav items={items} compact={clinician} helpFrom={helpFrom} />}
                {/* Short phone-width screens (e.g. 200% zoom on a laptop) push the bottom bar into the page flow,
                    so Help stays reachable from the header. */}
                <NavLink
                  to="/help"
                  state={{ from: helpFrom }}
                  className={[
                    "min-h-14 items-center gap-2 rounded-control px-4 text-lead font-bold text-ground no-underline hover:bg-mint-deep",
                    nav ? "hidden max-lg:[@media(max-height:540px)]:flex" : "flex",
                  ].join(" ")}
                >
                  <HelpIcon className="size-8" />
                  Help
                </NavLink>
                {/* Signing out is one click from any page: clinicians often work on shared clinic computers,
                    and patients may share a family computer or tablet. */}
                {nav && <SignOutButton audience={clinician ? "clinician" : "patient"} />}
              </div>
            </div>
          </header>
        )}

        <main
          id="main"
          className={
            fullScreen
              ? "flex min-h-0 w-full flex-1 flex-col px-6 py-6 sm:px-8"
              : [
                  `mx-auto w-full ${width} flex-1 px-6 pt-8 sm:px-10 lg:pb-16 md:pt-10 [@media(max-height:540px)]:pb-10`,
                  nav ? "pb-36" : "pb-12",
                ].join(" ")
          }
        >
          {children}
        </main>

        {!fullScreen && items && <BottomNav items={items} helpFrom={helpFrom} />}
      </div>
    </FullScreenContext.Provider>
  );
}
