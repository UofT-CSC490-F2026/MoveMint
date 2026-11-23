import { useAuth } from "../auth/AuthContext.jsx";
import Button from "../components/Button.jsx";

// Clinicians can sign in, but their dashboard is a later build step.
export default function ClinicianSoon() {
  const { user, signOut } = useAuth();
  return (
    <section className="max-w-3xl">
      <h1 className="text-display font-bold tracking-[-0.02em]">Hello, {user.firstName}</h1>
      <p className="mt-4 text-lead text-ink-soft [text-wrap:pretty]">
        The clinician dashboard is not ready yet. Patient screens are only for patient accounts.
      </p>
      <Button variant="secondary" className="mt-10" onClick={() => signOut()}>
        Sign out
      </Button>
    </section>
  );
}
