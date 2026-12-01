import { useAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import PageTitle from "@/components/ui/PageTitle.jsx";

/** A clinician removed from their clinic (backend: no_clinic). Their sign-in still works; nothing else does. */
export default function NoClinic() {
  const auth = useAuth();
  return (
    <section aria-labelledby="no-clinic-heading" className="flex max-w-3xl flex-col gap-6">
      <PageTitle id="no-clinic-heading">
        You’re no longer part of a clinic
      </PageTitle>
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
