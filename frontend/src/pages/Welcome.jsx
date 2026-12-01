import { useAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import { ArrowIcon, CameraIcon, ProgressIcon, TicketIcon } from "@/components/ui/Icons.jsx";
import { Notice } from "@/components/ui/TextField.jsx";
import { MOCK_HINT } from "@/mocks/accounts.js";
// Build-time constants: a production build leaves out the demo and developer hints.
import { DEV_TOKEN, USE_MOCKS } from "@/config.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

const STEPS = [
  {
    Icon: TicketIcon,
    title: "Make your account",
    text: "Start free, or join with the code from your care team.",
  },
  {
    Icon: CameraIcon,
    title: "Exercise at home",
    text: "Short daily exercises. Your camera helps count them.",
  },
  {
    Icon: ProgressIcon,
    title: "See your progress",
    text: "Watch it build day by day. With a care team, they see it too.",
  },
];

/** First screen when signed out: sign in, make a free account, or start with the code from the care team. */
export default function Welcome() {
  const { notice, canSignUp, canSignUpFree, providerKind } = useAuth();
  return (
    <section aria-labelledby="welcome-heading" className="flex flex-col gap-10 md:gap-14">
      <div className="mx-auto flex w-full max-w-4xl flex-col gap-8">
        <header className="mx-auto max-w-2xl text-center">
          <PageTitle id="welcome-heading" className="[text-wrap:balance]">
            Welcome to MoveMint
          </PageTitle>
          <p className="mt-3 text-lead text-ink-soft [text-wrap:pretty]">
            Short daily exercises to help you stay steady and strong, on your own or with your care team.
          </p>
        </header>

        <Notice>{notice}</Notice>

        <div className={`grid gap-6 ${canSignUp ? "md:grid-cols-2" : "mx-auto w-full sm:max-w-xl"}`}>
          <div className="flex flex-col gap-4 rounded-control border-4 border-mint bg-mint-pale p-6">
            <h2 className="text-title font-bold">Used MoveMint before?</h2>
            <Button to="/sign-in" size="hero" className="mt-auto w-full justify-between!">
              <span>Sign in</span>
              <ArrowIcon className="size-10 shrink-0" />
            </Button>
          </div>

          {canSignUp && (
            <div className="flex flex-col gap-4 rounded-control border-4 border-ink/20 p-6">
              <h2 className="text-title font-bold">New to MoveMint?</h2>
              <p className="text-lead text-ink-soft [text-wrap:pretty]">
                {canSignUpFree
                  ? "It’s free. A few questions first, so your exercises suit you. A family member can help you get set up."
                  : "Start with the code from your care team. A family member can help you get set up."}
              </p>
              <div className="mt-auto flex flex-col gap-3">
                {canSignUpFree && (
                  <Button to="/join?flow=free" className="justify-between!">
                    <span>Create a free account</span>
                    <ArrowIcon className="size-8 shrink-0" />
                  </Button>
                )}
                <Button to="/join" variant={canSignUpFree ? "secondary" : "primary"}>
                  I have a code from my care team
                </Button>
              </div>
            </div>
          )}
        </div>
      </div>

      <HowItWorks />

      {providerKind !== "cognito" && (
        <div className="border-t-2 border-ink/15 pt-8">
          {USE_MOCKS && providerKind === "mock" && <DemoHint />}
          {DEV_TOKEN && providerKind === "dev" && (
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
        </div>
      )}
    </section>
  );
}

function HowItWorks() {
  return (
    <section aria-labelledby="how-heading" className="flex flex-col gap-6">
      <h2 id="how-heading" className="text-title font-bold">
        How it works
      </h2>
      <ol className="grid gap-6 md:grid-cols-3">
        {STEPS.map(({ Icon, title, text }, index) => (
          <li key={title} className="flex gap-4 md:flex-col">
            <span className="flex size-16 shrink-0 items-center justify-center rounded-full bg-mint text-ground">
              <Icon className="size-9" />
            </span>
            <div>
              <p className="text-lead font-bold">
                <span className="sr-only">Step {index + 1}: </span>
                {title}
              </p>
              <p className="mt-1 text-body text-ink-soft [text-wrap:pretty]">{text}</p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}

function DemoHint() {
  return (
    <aside aria-label="Demo accounts" className="rounded-control border-4 border-dashed border-ink-soft p-5 text-body">
      <p className="font-bold">Demo mode (no backend)</p>
      <p className="mt-1 text-ink-soft [text-wrap:pretty]">
        Sign in as {MOCK_HINT.email} (or {MOCK_HINT.freeEmail}, a free account, or lee@example.com, a clinician), or
        join with code {MOCK_HINT.code}. Any 6 digits work as the email code. Codes USED2026 and OLD20260 show the error
        messages.
      </p>
    </aside>
  );
}
