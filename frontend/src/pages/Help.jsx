import { useAuth } from "../auth/AuthContext.jsx";
import Button from "../components/Button.jsx";

// Placeholder until the help screen is designed. Open to everyone, signed in or not.
export default function Help() {
  const { status, user, signOut } = useAuth();
  const signedIn = status === "signedIn";
  return (
    <section className="flex max-w-2xl flex-col gap-10">
      <div>
        <h1 className="text-display font-bold tracking-[-0.02em]">Help</h1>
        <p className="mt-4 text-lead text-ink-soft">
          If you feel unwell, stop exercising and sit down. If it is an emergency, call 911.
        </p>
        <p className="mt-4 text-body text-ink-soft">How-to guides and your clinician’s contact details will show here.</p>
        <Button to={signedIn ? "/" : "/welcome"} variant="secondary" className="mt-10">
          {signedIn ? "Back to Today" : "Back"}
        </Button>
      </div>

      {(signedIn || status === "needsCode") && (
        <section aria-labelledby="account-heading" className="border-t-2 border-ink/15 pt-8">
          <h2 id="account-heading" className="text-title font-bold">
            Your account
          </h2>
          <p className="mt-3 text-lead text-ink-soft">
            {signedIn ? `You are signed in as ${user.firstName}.` : "You are signed in."} On a shared computer, sign
            out when you are done.
          </p>
          <Button variant="secondary" className="mt-6" onClick={() => signOut()}>
            Sign out
          </Button>
        </section>
      )}
    </section>
  );
}
