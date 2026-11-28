import { useAuth } from "../auth/AuthContext.jsx";
import Button from "../components/Button.jsx";
import { ArrowIcon } from "../components/Icons.jsx";
import { Notice } from "../components/TextField.jsx";
import { MOCK_HINT } from "../mocks/accounts.js";

/** First screen when signed out: sign in, or start with the code from the care team. */
export default function Welcome() {
  const { notice, canSignUp, providerKind } = useAuth();
  return (
    <section aria-labelledby="welcome-heading" className="flex max-w-3xl flex-col gap-8 md:gap-10">
      <header>
        <h1 id="welcome-heading" className="text-display font-bold tracking-[-0.02em] [text-wrap:balance]">
          Welcome to MoveMint
        </h1>
        <p className="mt-3 text-lead text-ink-soft [text-wrap:pretty]">
          Short daily exercises from your care team, to help you stay steady and strong.
        </p>
      </header>

      <Notice>{notice}</Notice>

      <div className="flex flex-col gap-3">
        <h2 className="text-title font-bold">Used MoveMint before?</h2>
        <Button to="/sign-in" size="hero" className="w-full justify-between! sm:max-w-xl">
          <span>Sign in</span>
          <ArrowIcon className="size-10 shrink-0" />
        </Button>
      </div>

      {canSignUp && (
        <div className="flex flex-col gap-3">
          <h2 className="text-title font-bold">New to MoveMint?</h2>
          <p className="text-lead text-ink-soft [text-wrap:pretty]">
            You need the code from your care team. A family member can help you get set up.
          </p>
          <Button to="/join" variant="secondary" className="self-start">
            I have a code
          </Button>
        </div>
      )}

      {providerKind === "mock" && <DemoHint />}
      {providerKind === "dev" && (
        <p className="text-body text-ink-soft">
          Developer mode: “Sign in” uses the VITE_DEV_TOKEN from frontend/.env.local.
        </p>
      )}
      {providerKind === "none" && (
        <p className="text-body text-ink-soft">
          Sign-in isn’t set up: add VITE_COGNITO_REGION and VITE_COGNITO_CLIENT_ID, or a VITE_DEV_TOKEN, to
          frontend/.env.local.
        </p>
      )}
    </section>
  );
}

function DemoHint() {
  return (
    <aside aria-label="Demo accounts" className="rounded-control border-4 border-dashed border-ink-soft p-5 text-body">
      <p className="font-bold">Demo mode (no backend)</p>
      <p className="mt-1 text-ink-soft [text-wrap:pretty]">
        Sign in as {MOCK_HINT.email} (or lee@example.com, a clinician), or join with code {MOCK_HINT.code}. Any 6
        digits work as the email code. Codes USED2026 and OLD20260 show the error messages.
      </p>
    </aside>
  );
}
