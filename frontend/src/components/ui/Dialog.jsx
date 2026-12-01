import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

const FOCUSABLE =
  'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * A modal over the page: the one way MoveMint shows a dialog, so keyboard and screen-reader behaviour is the
 * same everywhere.
 * - It's in its own layer at the end of <body>, and the page behind is inert (can't be clicked, tabbed to,
 *   or read), even if the screen behind moves focus (e.g. the Paused screen focusing "Carry on").
 * - Focus starts on `initialFocus` (the safest choice, so a stray Enter does no harm), Tab and Shift+Tab
 *   stay inside, Escape calls onClose, and focus goes back to where it was when the dialog closes.
 * - role "alertdialog" for a question that needs an answer (sign out? still there?), "dialog" otherwise.
 *
 *   <Dialog labelledBy="x-title" describedBy="x-text" initialFocus={stayRef} onClose={cancel}
 *     className="w-full max-w-2xl rounded-control border-4 border-ink bg-ground p-6">...</Dialog>
 *
 * closeOnBackdrop: a click outside the panel closes it too (only where closing is the safe choice).
 */
export default function Dialog({
  role = "dialog",
  labelledBy,
  describedBy,
  initialFocus,
  onClose,
  closeOnBackdrop = false,
  className = "",
  overlayClassName = "p-4",
  children,
}) {
  const panelRef = useRef(null);
  const [host] = useState(() => document.createElement("div"));
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });

  useEffect(() => {
    const returnTo = document.activeElement;
    document.body.appendChild(host);
    const behind = [...document.body.children].filter((el) => el !== host && !el.inert);
    behind.forEach((el) => (el.inert = true));
    const start = () => (initialFocus?.current ?? panelRef.current)?.focus();
    start();
    const keepFocus = (event) => {
      if (!host.contains(event.target)) start();
    };
    document.addEventListener("focusin", keepFocus);
    return () => {
      document.removeEventListener("focusin", keepFocus);
      behind.forEach((el) => (el.inert = false));
      host.remove();
      returnTo?.focus?.();
    };
    // Once, when it opens: initialFocus is a ref, read when it's used.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [host]);

  const onKeyDown = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      onCloseRef.current?.();
      return;
    }
    if (event.key !== "Tab") return;
    const items = [...panelRef.current.querySelectorAll(FOCUSABLE)];
    if (items.length === 0) return;
    const first = items[0];
    const last = items[items.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };

  return createPortal(
    <div
      className={`fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-ink/70 ${overlayClassName}`}
      onClick={closeOnBackdrop ? (event) => event.target === event.currentTarget && onCloseRef.current?.() : undefined}
    >
      <div
        ref={panelRef}
        role={role}
        aria-modal="true"
        aria-labelledby={labelledBy}
        aria-describedby={describedBy}
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className={`outline-none ${className}`}
      >
        {children}
      </div>
    </div>,
    host,
  );
}
