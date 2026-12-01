import { useAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";

/** A clinician removed from their clinic (backend: no_clinic). Their sign-in still works; nothing else does. */
export default function NoClinic() {
  const auth = useAuth();
  return (
    <section aria-labelledby="no-clinic-heading" className="flex max-w-3xl flex-col gap-6">
      <h1 id="no-clinic-heading" className="text-display font-bold tracking-[-0.02em]">
        You’re no longer part of a clinic
      </h1>
      <p className="text-lead [text-wrap:pretty]">
        Your sign-in still works, but you can’t see any patients. If this is a mistake, ask your clinic’s head to invite
        you again.
      </p>
      <Button variant="secondary" onClick={() => auth.signOut()} className="self-start">
        Sign out
      </Button>
    </section>
  );
}
