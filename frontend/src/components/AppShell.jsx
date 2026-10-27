import { NavLink } from "react-router-dom";
import { HelpIcon, ProgressIcon, TodayIcon } from "./Icons.jsx";
import Logo from "./Logo.jsx";

const NAV = [
  { to: "/", label: "Today", Icon: TodayIcon, end: true },
  { to: "/progress", label: "My Progress", Icon: ProgressIcon },
  { to: "/help", label: "Help", Icon: HelpIcon },
];

function Wordmark() {
  return (
    <span className="flex items-center gap-3">
      <Logo className="size-14" />
      <span className="text-title font-bold tracking-[-0.01em]">MoveMint</span>
    </span>
  );
}

/** Laptop and tablet: the same three destinations sit in the header bar, like a line's stop list. */
function TopNav() {
  return (
    <nav aria-label="Main" className="hidden md:block">
      <ul className="flex items-center gap-2">
        {NAV.map(({ to, label, Icon, end }) => (
          <li key={to}>
            <NavLink
              to={to}
              end={end}
              className={({ isActive }) =>
                [
                  "flex h-16 items-center gap-3 rounded-control px-5 text-lead font-bold no-underline transition-[background-color]",
                  isActive ? "bg-ground text-mint" : "text-ground hover:bg-mint-deep",
                ].join(" ")
              }
            >
              <Icon className="size-8" />
              {label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** Phones: the same destinations as a fixed bottom bar. */
function BottomNav() {
  return (
    // On short screens (e.g. 200% zoom on a laptop) the bar joins the page flow so it never covers half the view.
    <nav
      aria-label="Main"
      className="fixed inset-x-0 bottom-0 z-10 border-t-2 border-ink/15 bg-ground md:hidden [@media(max-height:540px)]:static"
    >
      <ul className="grid h-24 grid-cols-3">
        {NAV.map(({ to, label, Icon, end }) => (
          <li key={to} className="flex">
            <NavLink
              to={to}
              end={end}
              className={({ isActive }) =>
                [
                  "relative flex flex-1 flex-col items-center justify-center gap-1 text-lg font-bold leading-tight no-underline",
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

export default function AppShell({ children }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <a
        href="#main"
        className="sr-only z-50 rounded-control bg-ink px-6 py-4 text-ground focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
      >
        Skip to main content
      </a>

      <header className="on-mint bg-mint text-ground">
        <div className="mx-auto flex h-24 w-full max-w-6xl items-center justify-between gap-6 px-6 sm:px-10">
          <Wordmark />
          <TopNav />
          {/* Short phone-width screens (e.g. 200% zoom on a laptop) push the bottom bar into the page flow,
              so Help stays reachable from the header. */}
          <NavLink
            to="/help"
            className="hidden min-h-14 items-center gap-2 rounded-control px-4 text-lead font-bold text-ground no-underline hover:bg-mint-deep max-md:[@media(max-height:540px)]:flex"
          >
            <HelpIcon className="size-8" />
            Help
          </NavLink>
        </div>
      </header>

      <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-6 pb-36 pt-8 sm:px-10 md:pb-16 md:pt-10 [@media(max-height:540px)]:pb-10">
        {children}
      </main>

      <BottomNav />
    </div>
  );
}
