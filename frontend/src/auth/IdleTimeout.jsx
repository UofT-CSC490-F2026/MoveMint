import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import Button from "@/components/ui/Button.jsx";
import { NOTICES, useAuth } from "@/auth/AuthContext.jsx";
import { IDLE_MINUTES } from "@/config.js";

// Sign out after a while with no use, to protect health information on shared computers.
// Never during an exercise: people exercise hands-free, away from the keyboard.
const IDLE_MS = IDLE_MINUTES * 60_000;
const WARNING_MS = Math.min(2 * 60_000, IDLE_MS / 2);
const ACTIVITY = ["pointerdown", "keydown", "wheel", "touchstart"];

const isExercising = (pathname) => pathname.startsWith("/session/");

function formatLeft(ms) {
  const seconds = Math.max(0, Math.ceil(ms / 1000));
  const minutes = Math.floor(seconds / 60);
  const rest = String(seconds % 60).padStart(2, "0");
  return `${minutes}:${rest}`;
}

/** Spoken summary for screen readers, only every 30 seconds so it doesn't talk over everything. */
function spokenLeft(ms) {
  const seconds = Math.max(0, Math.ceil(ms / 30_000) * 30);
  if (seconds >= 60) {
    const minutes = seconds / 60;
    return `${minutes} minute${minutes === 1 ? "" : "s"}`;
  }
  return `${seconds} seconds`;
}

export default function IdleTimeout() {
  const { signOut } = useAuth();
  const { pathname } = useLocation();
  const lastActive = useRef(Date.now());
  const [left, setLeft] = useState(null); // ms until sign-out while the warning shows, else null
  const warning = left !== null;
  const paused = isExercising(pathname);

  const stayIn = useCallback(() => {
    lastActive.current = Date.now();
    setLeft(null);
  }, []);

  // Activity counts only while the warning is hidden: once it shows, the person answers it.
  useEffect(() => {
    if (warning) return undefined;
    const mark = () => {
      lastActive.current = Date.now();
    };
    ACTIVITY.forEach((name) => window.addEventListener(name, mark, { passive: true }));
    return () => ACTIVITY.forEach((name) => window.removeEventListener(name, mark));
  }, [warning]);

  // Leaving an exercise starts the clock fresh.
  useEffect(() => {
    lastActive.current = Date.now();
  }, [paused]);

  useEffect(() => {
    if (paused) {
      setLeft(null);
      return undefined;
    }
    const tick = () => {
      const remaining = IDLE_MS - (Date.now() - lastActive.current);
      if (remaining <= 0) signOut(NOTICES.idle);
      else setLeft(remaining <= WARNING_MS ? remaining : null);
    };
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [paused, signOut]);

  if (!warning) return null;
  return <IdleWarning left={left} onStay={stayIn} onSignOut={() => signOut(NOTICES.signedOut)} />;
}

function IdleWarning({ left, onStay, onSignOut }) {
  const stayRef = useRef(null);
  const dialogRef = useRef(null);
  const returnFocus = useRef(null);

  useEffect(() => {
    returnFocus.current = document.activeElement;
    stayRef.current?.focus();
    return () => returnFocus.current?.focus?.();
  }, []);

  // Keep focus inside the dialog; Escape means "keep me signed in".
  const onKeyDown = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      onStay();
      return;
    }
    if (event.key !== "Tab") return;
    const buttons = [...dialogRef.current.querySelectorAll("button")];
    const first = buttons[0];
    const last = buttons[buttons.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-ink/70 p-4">
      <div
        ref={dialogRef}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="idle-title"
        aria-describedby="idle-text"
        onKeyDown={onKeyDown}
        className="w-full max-w-2xl rounded-control border-4 border-ink bg-ground p-6 sm:p-10"
      >
        <h2 id="idle-title" className="text-display font-bold tracking-[-0.02em]">
          Are you still there?
        </h2>
        <p id="idle-text" className="mt-4 text-lead [text-wrap:pretty]">
          To keep your information safe, we will sign you out soon.
        </p>
        <p className="tabular mt-6 flex items-baseline gap-3" aria-hidden="true">
          <span className="text-signage font-bold tracking-[-0.03em]">{formatLeft(left)}</span>
          <span className="text-lead font-bold">left</span>
        </p>
        <p className="sr-only" aria-live="polite">
          About {spokenLeft(left)} left.
        </p>
        <div className="mt-8 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <Button ref={stayRef} size="hero" onClick={onStay}>
            Keep me signed in
          </Button>
          <Button variant="secondary" onClick={onSignOut}>
            Sign out
          </Button>
        </div>
      </div>
    </div>
  );
}
