import { useRef } from "react";
import Button from "@/components/ui/Button.jsx";
import Dialog from "@/components/ui/Dialog.jsx";

/**
 * Asks before signing out. Two versions:
 * - patient (older adults): large type, plain words, big stacked buttons. "Stay signed in" is the
 *   biggest, safest choice and has focus, so a stray Enter never signs anyone out.
 * - clinician: a compact panel sized like their other screens, with Cancel / Sign out side by side.
 * Escape or a click outside the panel keeps the person signed in.
 */
export default function SignOutConfirm({ audience = "patient", onCancel, onConfirm }) {
  const stayRef = useRef(null);
  const clinician = audience === "clinician";

  return (
    <Dialog
      role="alertdialog"
      labelledBy="sign-out-title"
      describedBy="sign-out-text"
      initialFocus={stayRef}
      onClose={onCancel}
      closeOnBackdrop
      className={
        clinician
          ? "w-full max-w-md rounded-control border-2 border-ink/20 bg-ground p-6 text-left text-ink shadow-xl"
          : "w-full max-w-2xl rounded-control border-4 border-ink bg-ground p-6 text-left text-ink sm:p-10"
      }
    >
        {clinician ? (
          <>
            <h2 id="sign-out-title" className="text-xl font-bold">
              Sign out?
            </h2>
            <p id="sign-out-text" className="mt-2 text-lg text-ink-soft [text-wrap:pretty]">
              You'll need a new email code to sign back in. Unsaved changes on this page will be lost.
            </p>
            <div className="mt-6 flex flex-col-reverse gap-3 sm:flex-row sm:justify-end">
              <button
                ref={stayRef}
                type="button"
                onClick={onCancel}
                className="h-12 rounded-control border-2 border-ink px-5 text-lg font-bold hover:bg-ground-deep"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={onConfirm}
                className="h-12 rounded-control bg-mint px-5 text-lg font-bold text-ground hover:bg-mint-deep"
              >
                Sign out
              </button>
            </div>
          </>
        ) : (
          <>
            <h2 id="sign-out-title" className="text-display font-bold tracking-[-0.02em]">
              Do you want to sign out?
            </h2>
            <p id="sign-out-text" className="mt-4 text-lead [text-wrap:pretty]">
              To come back, we will send a code to your email.
            </p>
            <div className="mt-8 flex flex-col gap-4">
              <Button ref={stayRef} size="hero" onClick={onCancel}>
                No, stay signed in
              </Button>
              <Button variant="secondary" onClick={onConfirm}>
                Yes, sign me out
              </Button>
            </div>
          </>
        )}
    </Dialog>
  );
}
