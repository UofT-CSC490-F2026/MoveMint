import { useNavigate } from "react-router-dom";
import Button from "@/components/ui/Button.jsx";
import { OFFLINE_TITLE } from "@/copy/common.js";
import PageTitle from "@/components/ui/PageTitle.jsx";

const INVITE_PROBLEMS = {
  expired: {
    title: "This invitation has run out",
    text: "Ask your care team to send a new one. If they gave you a code on paper, you can type it instead.",
  },
  used: {
    title: "This invitation has already been used",
    text: "If you joined with it, sign in with your email. If not, ask your care team to send a new one.",
  },
  invalid: {
    title: "This invitation didn’t work",
    text: "Check that you opened the newest email from your care team, or type the code they gave you.",
  },
  offline: {
    title: OFFLINE_TITLE,
    text: "Check that your internet is on, then try again.",
  },
};

/** The invite can't be used (or couldn't be checked): say why, and what to do instead. */
export function InviteProblem({ info, headingRef, signedIn, onRetry, onTypeCode }) {
  const navigate = useNavigate();
  const { title, text } = INVITE_PROBLEMS[info.status];
  return (
    <section aria-labelledby="invite-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <header>
        <PageTitle
          id="invite-heading"
          ref={headingRef}
          tabIndex={-1} className="[text-wrap:balance]"
        >
          {title}
        </PageTitle>
        <p className="mt-4 text-lead [text-wrap:pretty]">{text}</p>
      </header>
      <div className="flex flex-wrap gap-4">
        {info.status === "offline" ? (
          <Button size="hero" onClick={onRetry}>
            Try again
          </Button>
        ) : signedIn ? (
          <Button size="hero" onClick={() => navigate("/", { replace: true })}>
            Go to Today
          </Button>
        ) : info.status === "used" ? (
          <Button size="hero" to="/sign-in">
            Sign in
          </Button>
        ) : (
          <Button size="hero" onClick={onTypeCode}>
            Type a code instead
          </Button>
        )}
        {!signedIn && (
          <Button variant="secondary" onClick={() => navigate("/welcome")}>
            Back
          </Button>
        )}
      </div>
    </section>
  );
}
