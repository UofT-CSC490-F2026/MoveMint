import { useEffect, useRef, useState } from "react";
import { Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { ApiError, getMyBirthYear, lookupInvite, redeemReferralCode } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import { AuthFailure } from "@/auth/providers.js";
import { signedInEmail } from "@/auth/tokens.js";
import Button from "@/components/ui/Button.jsx";
import { ArrowIcon } from "@/components/ui/Icons.jsx";
import TextField, { FormError, Notice } from "@/components/ui/TextField.jsx";
import { forgetInvite, takeInvite } from "@/lib/invite.js";
import { looksLikeEmail } from "@/pages/SignIn.jsx";

/**
 * New patient, one question per screen: code → first name → year of birth → email → the code from
 * the email, then the care team's code is redeemed (POST /api/patients). There is no password: the
 * email code makes the account and signs them in (Cognito takes it as the sign-in), and later sign-ins
 * are an email code too. Someone who already has an account but no code yet
 * (backend: not_registered) only gets code → first name → year of birth. Each step is in the address (?step=), so
 * the browser's Back button works. If the code turns out to be wrong at the end, they come back to
 * the code step with the reason; their account is already made, so the other steps are skipped.
 *
 * Opened from an emailed invite (/join#invite=CODE, see lib/invite.js), the code step is skipped and the
 * first name is filled in from the invite. If the invite ran out or was used, that's said straight away.
 * Someone already signed in as a patient (they had an account: discharged, or moving clinicians) gets one
 * screen instead: join this clinician's care team, with their year of birth only if it's missing.
 */
const NEW_ACCOUNT_STEPS = ["code", "name", "born", "email", "verify"];
const CODE_ONLY_STEPS = ["code", "name", "born"];
// Adults only, and nobody older than this (same limits as the backend): anything else is a typo.
const MIN_AGE = 18;
const MAX_AGE = 120;

/** A problem with the year of birth, in plain words, or null when it's fine. */
export function birthYearProblem(value, now = new Date()) {
  if (!/^\d{4}$/.test(value)) return "Type the year you were born, with 4 numbers, like 1948.";
  const age = now.getFullYear() - Number(value);
  if (age < MIN_AGE) return "MoveMint is for adults. Check the year, or ask your care team.";
  if (age > MAX_AGE) return "Check the year you were born. It looks like 1948.";
  return null;
}
const ACCOUNT_STEPS = new Set(["email", "verify"]);
const CODE_ERRORS = new Set(["invalid_code", "code_used", "code_expired"]);
const INVITE_STATUS = { code_used: "used", code_expired: "expired", invalid_code: "invalid" };

const normalizeCode = (value) => value.replace(/[\s-]/g, "").toUpperCase();

export default function Join() {
  const auth = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const resume = location.state?.resumeVerify ? location.state : null;

  // The emailed invite's code, if they came from one. Read once: it's taken out of the address.
  const [invite, setInvite] = useState(() => takeInvite());
  // What the invite says: { status: "checking" | "active" | "used" | "expired" | "invalid" | "offline", ... }
  const [inviteInfo, setInviteInfo] = useState(() => (invite ? { status: "checking" } : null));
  const baseSteps = auth.status === "needsCode" ? CODE_ONLY_STEPS : NEW_ACCOUNT_STEPS;
  // Decided once, so the steps don't change under the person when their account gets made.
  const [steps, setSteps] = useState(() => (invite ? baseSteps.filter((s) => s !== "code") : baseSteps));
  const [accountReady, setAccountReady] = useState(auth.status === "needsCode");
  const [values, setValues] = useState({
    code: invite ?? "",
    name: "",
    born: "",
    email: resume?.email ?? "",
    verify: "",
  });
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const [finishing, setFinishing] = useState(false);
  const [sentAgain, setSentAgain] = useState(false);

  // A step in the address that doesn't fit (e.g. after a reload, which forgets what was typed) starts over.
  const requested = params.get("step");
  let step = steps.includes(requested) ? requested : steps[0];
  const index = steps.indexOf(step);
  const before = steps.slice(0, index).find((name) => !(accountReady && ACCOUNT_STEPS.has(name)) && isEmpty(name));
  function isEmpty(name) {
    if (name === "verify") return false;
    return !(name === "code" ? normalizeCode(values.code) : values[name]?.trim?.());
  }
  if (before && !(resume && step === "verify")) step = before;

  const checkInvite = () => {
    setInviteInfo({ status: "checking" });
    lookupInvite(invite)
      .then((info) => {
        setInviteInfo(info);
        if (info.status !== "active") forgetInvite();
        else if (info.firstName) setValues((v) => (v.name ? v : { ...v, name: info.firstName }));
      })
      .catch((error) => setInviteInfo({ status: error instanceof ApiError && error.code === "invalid_code" ? "invalid" : "offline" }));
  };
  useEffect(() => {
    if (invite) checkInvite();
    // Once, for the invite they arrived with.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /** The invite can't be used: type a code from a letter instead, the usual way. */
  function typeCodeInstead() {
    forgetInvite();
    setInvite(null);
    setInviteInfo(null);
    setSteps(baseSteps);
    setValues((v) => ({ ...v, code: "" }));
    go(baseSteps[0], { replace: true });
  }

  const headingRef = useRef(null);
  const inputRef = useRef(null);
  useEffect(() => {
    setErrors((current) => (current.keep ? { ...current, keep: false } : {}));
    setSentAgain(false);
    headingRef.current?.focus();
  }, [step, inviteInfo?.status]);

  const set = (name) => (event) => setValues((v) => ({ ...v, [name]: event.target.value }));
  const go = (name, { replace = false, error } = {}) => {
    if (error) setErrors({ [name]: error, keep: true });
    setParams({ step: name }, { replace, state: location.state });
  };
  const showError = (field, message) => {
    setErrors({ [field]: message });
    if (field !== "form") inputRef.current?.focus();
  };

  /** The next step not already done (account steps are skipped once the account exists). */
  const nextAfter = (name) =>
    steps.slice(steps.indexOf(name) + 1).find((s) => !(accountReady && ACCOUNT_STEPS.has(s))) ?? null;

  async function finish() {
    setFinishing(true);
    setErrors({});
    try {
      await auth.finishSignUp({ referralCode: normalizeCode(values.code), firstName: values.name.trim(),
        birthYear: Number(values.born.trim()) });
      forgetInvite();
      // Signed in: the app switches to Today.
    } catch (error) {
      setFinishing(false);
      if (invite && error instanceof ApiError && INVITE_STATUS[error.code]) {
        forgetInvite();
        setInviteInfo({ status: INVITE_STATUS[error.code] });
      } else if (error instanceof ApiError && error.code === "invite_wrong_email") {
        // Their account is made, with another email: only signing up again with the invited one helps.
        setErrors({ form: error.message, wrongEmail: true });
      } else if (error instanceof ApiError && CODE_ERRORS.has(error.code)) {
        go("code", { error: error.message });
      } else if (error instanceof ApiError && error.code === "invalid_birth_year") {
        go("born", { error: error.message });
      } else {
        setErrors({ form: error.message || "Something went wrong. Please try again." });
      }
    }
  }

  /** Right after the email code: signed in without a second code, then on to the care team's code. */
  async function signInNewAccount() {
    const status = await auth.signInAfterSignUp({ email: values.email });
    setAccountReady(true);
    if (status === "needsCode") {
      // Came from Sign in to confirm their email: they haven't typed their code or name yet.
      if (!normalizeCode(values.code) || !values.name.trim() || !values.born.trim()) go("code", { replace: true });
      else await finish();
    }
    else if (status === "signedIn") navigate("/", { replace: true }); // they had already joined
    else setErrors({ form: "We couldn't reach MoveMint. Check that your internet is on, then try again." });
  }

  async function submit(event) {
    event.preventDefault();
    if (busy || finishing) return;
    const value = values[step]?.trim?.() ?? "";
    setBusy(true);
    try {
      if (step === "code") {
        const code = normalizeCode(values.code);
        if (!code) return showError("code", "Type the code from your care team.");
        if (!/^[A-Z0-9]{8}$/.test(code)) {
          return showError("code", "The code has 8 letters and numbers. Check the letter or email from your care team.");
        }
      }
      if (step === "name" && !value) return showError("name", "Type your first name.");
      if (step === "born") {
        const problem = birthYearProblem(value);
        if (problem) return showError("born", problem);
      }
      if (step === "email") {
        if (!value) return showError("email", "Type your email.");
        if (!looksLikeEmail(value)) return showError("email", "Check your email. It looks like name@example.com.");
        const { needsConfirmation } = await auth.signUp({ email: values.email });
        // Already confirmed (an admin set it up): nothing to type, so they sign in with a code instead.
        if (!needsConfirmation) {
          return navigate("/sign-in", { state: { email: values.email, notice: "Your account is ready. Sign in to finish." } });
        }
      }
      if (step === "verify") {
        if (!/^\d{6}$/.test(value)) return showError("verify", "The code in the email has 6 numbers.");
        await auth.confirmSignUp({ email: values.email, code: value });
        return await signInNewAccount();
      }
      const next = nextAfter(step);
      if (next) go(next);
      else await finish();
    } catch (error) {
      if (error instanceof AuthFailure) {
        const field = { wrong_code: "verify", code_expired: "verify" }[error.code] ?? "form";
        showError(field, error.message);
        if (error.code === "sign_in_to_finish") setErrors({ form: error.message, signIn: true });
      } else {
        setErrors({ form: error.message || "Something went wrong. Please try again." });
      }
    } finally {
      setBusy(false);
    }
  }

  async function sendAgain() {
    setErrors({});
    try {
      await auth.resendCode({ email: values.email });
      setSentAgain(true);
    } catch (error) {
      setErrors({ form: error.message });
    }
  }

  const stepLabel = `Getting started · Step ${steps.indexOf(step) + 1} of ${steps.length}`;

  if (inviteInfo?.status === "checking") {
    return (
      <section aria-busy="true" className="max-w-3xl">
        <h1 ref={headingRef} tabIndex={-1} className="text-display font-bold tracking-[-0.02em] outline-none">
          Opening your invitation…
        </h1>
      </section>
    );
  }

  if (inviteInfo && inviteInfo.status !== "active") {
    return (
      <InviteProblem
        info={inviteInfo}
        headingRef={headingRef}
        signedIn={auth.status === "signedIn"}
        onRetry={checkInvite}
        onTypeCode={typeCodeInstead}
      />
    );
  }
  if (auth.status === "signedIn") {
    // Only here with an invite (App.jsx): an existing patient joining this clinician. finishing: they
    // just joined with it on this screen, so it's used up.
    if (!invite || finishing) return <Navigate to="/" replace />;
    return <JoinCareTeam code={invite} info={inviteInfo} headingRef={headingRef} />;
  }

  if (finishing) {
    return (
      <section aria-busy="true" className="max-w-3xl">
        <h1 ref={headingRef} tabIndex={-1} className="text-display font-bold tracking-[-0.02em] outline-none">
          Setting up your exercises…
        </h1>
        <p className="mt-3 text-lead text-ink-soft" aria-live="polite">
          This takes a few seconds.
        </p>
      </section>
    );
  }

  const isFirst = steps.indexOf(step) === 0;
  const content = STEP_CONTENT[step]({ values, set, errors, inputRef });
  if (inviteInfo && step === steps[0] && inviteInfo.clinician) {
    content.intro = `${inviteInfo.clinician}, your clinician, invited you to MoveMint. ${content.intro ?? "Check your first name, or change it."}`;
  }

  return (
    <form onSubmit={submit} noValidate aria-labelledby="join-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <header>
        <h1
          id="join-heading"
          ref={headingRef}
          tabIndex={-1}
          className="text-display font-bold tracking-[-0.02em] outline-none [text-wrap:balance]"
        >
          {content.title}
        </h1>
        <p className="mt-2 text-lead text-ink-soft">{stepLabel}</p>
        {content.intro && <p className="mt-4 text-lead [text-wrap:pretty]">{content.intro}</p>}
      </header>

      {content.field}

      {step === "verify" && (
        <>
          {sentAgain && <Notice>We sent a new code to {values.email}.</Notice>}
          {auth.providerKind === "mock" && <p className="text-body text-ink-soft">Demo mode: any 6 numbers work.</p>}
        </>
      )}

      <FormError>{errors.form}</FormError>
      {errors.form && step === "email" && /already an account/.test(errors.form) && (
        <Button to="/sign-in" state={{ email: values.email }} variant="secondary" className="self-start">
          Sign in instead
        </Button>
      )}
      {errors.signIn && (
        <Button to="/sign-in" state={{ email: values.email }} variant="secondary" className="self-start">
          Sign in
        </Button>
      )}
      {errors.wrongEmail && (
        <Button variant="secondary" onClick={() => auth.signOut()} className="self-start">
          Sign out and start again
        </Button>
      )}

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button type="submit" size="hero" disabled={busy} className="justify-between! sm:min-w-[20rem]">
          <span>{busy ? "Please wait…" : content.action ?? "Continue"}</span>
          {!busy && <ArrowIcon className="size-10 shrink-0" />}
        </Button>
        <div className="flex flex-wrap gap-4">
          {step === "verify" && (
            <Button variant="secondary" onClick={sendAgain}>
              Send a new code
            </Button>
          )}
          {isFirst && auth.status === "needsCode" ? (
            <Button variant="secondary" onClick={() => auth.signOut()}>
              Sign out
            </Button>
          ) : (
            <Button
              variant="secondary"
              onClick={() => (isFirst || resume ? navigate("/welcome") : navigate(-1))}
            >
              Back
            </Button>
          )}
        </div>
      </div>
    </form>
  );
}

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
    title: "We couldn’t reach MoveMint",
    text: "Check that your internet is on, then try again.",
  },
};

/** The invite can't be used (or couldn't be checked): say why, and what to do instead. */
function InviteProblem({ info, headingRef, signedIn, onRetry, onTypeCode }) {
  const navigate = useNavigate();
  const { title, text } = INVITE_PROBLEMS[info.status];
  return (
    <section aria-labelledby="invite-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <header>
        <h1
          id="invite-heading"
          ref={headingRef}
          tabIndex={-1}
          className="text-display font-bold tracking-[-0.02em] outline-none [text-wrap:balance]"
        >
          {title}
        </h1>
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

/**
 * Signed in already, with an invite: join this clinician's care team. Asks the year of birth only if they
 * never gave it. The old clinician (if any) no longer sees them.
 */
function JoinCareTeam({ code, info, headingRef }) {
  const auth = useAuth();
  const navigate = useNavigate();
  // Asked only if they never gave it. If the check is slow, the server says so on Join (birth_year_needed).
  const [needsYear, setNeedsYear] = useState(false);
  const [born, setBorn] = useState("");
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const inputRef = useRef(null);

  useEffect(() => {
    getMyBirthYear()
      .then((year) => setNeedsYear(!year?.birthYear))
      .catch(() => {}); // the server asks for it if it's really missing
  }, []);

  const who = info?.clinician ?? "Your clinician";
  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    if (needsYear) {
      const problem = birthYearProblem(born.trim());
      if (problem) {
        setErrors({ born: problem });
        inputRef.current?.focus();
        return;
      }
    }
    setBusy(true);
    setErrors({});
    try {
      await redeemReferralCode({ referralCode: code, birthYear: needsYear ? Number(born.trim()) : undefined });
      forgetInvite();
      await auth.retry();
      navigate("/", { replace: true });
    } catch (error) {
      if (error instanceof ApiError && error.code === "birth_year_needed") {
        setNeedsYear(true);
        setErrors({ born: error.message });
      } else if (error instanceof ApiError && error.code === "invalid_birth_year") {
        setErrors({ born: error.message });
      } else if (error instanceof ApiError && error.code === "invite_wrong_email") {
        const email = signedInEmail();
        setErrors({ form: email ? `${error.message} You are signed in as ${email}.` : error.message, wrongEmail: true });
      } else {
        setErrors({ form: error.message || "Something went wrong. Please try again." });
      }
    } finally {
      setBusy(false);
    }
  }

  function notNow() {
    forgetInvite();
    navigate("/", { replace: true });
  }

  return (
    <form onSubmit={submit} noValidate aria-labelledby="care-team-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <header>
        <h1
          id="care-team-heading"
          ref={headingRef}
          tabIndex={-1}
          className="text-display font-bold tracking-[-0.02em] outline-none [text-wrap:balance]"
        >
          {info?.clinician ? `Join ${info.clinician}’s care team` : "Join your new care team"}
        </h1>
        <p className="mt-4 text-lead [text-wrap:pretty]">
          {who} invited you. When you join, {info?.clinician ?? "they"} can see your exercises and progress, and
          set your plan. If someone else looked after you before, they will no longer see your information.
        </p>
      </header>

      {needsYear && (
        <TextField
          ref={inputRef}
          label="Year you were born"
          hint="4 numbers, like 1948"
          inputMode="numeric"
          autoComplete="bday-year"
          maxLength={4}
          value={born}
          onChange={(event) => setBorn(event.target.value)}
          error={errors.born}
          inputClassName="tabular max-w-xs"
        />
      )}

      <FormError>{errors.form}</FormError>
      {errors.wrongEmail && (
        <Button variant="secondary" onClick={() => auth.signOut()} className="self-start">
          Sign out
        </Button>
      )}

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button type="submit" size="hero" disabled={busy} className="justify-between! sm:min-w-[20rem]">
          <span>{busy ? "Please wait…" : "Join"}</span>
          {!busy && <ArrowIcon className="size-10 shrink-0" />}
        </Button>
        <Button variant="secondary" onClick={notNow}>
          Not now
        </Button>
      </div>
    </form>
  );
}

const STEP_CONTENT = {
  code: ({ values, set, errors, inputRef }) => ({
    title: "Enter your code",
    intro: "Your care team gave you a code with 8 letters and numbers. It may be on a letter or in an email.",
    field: (
      <TextField
        ref={inputRef}
        label="Code from your care team"
        size="code"
        autoComplete="off"
        autoCapitalize="characters"
        spellCheck={false}
        maxLength={12}
        value={values.code}
        onChange={set("code")}
        error={errors.code}
        inputClassName="max-w-md"
      />
    ),
  }),
  name: ({ values, set, errors, inputRef }) => ({
    title: "What should we call you?",
    field: (
      <TextField
        ref={inputRef}
        label="Your first name"
        autoComplete="given-name"
        maxLength={100}
        value={values.name}
        onChange={set("name")}
        error={errors.name}
        inputClassName="max-w-xl"
      />
    ),
  }),
  born: ({ values, set, errors, inputRef }) => ({
    title: "What year were you born?",
    intro: "Your care team uses your age to choose exercises that suit you. We only keep the year.",
    field: (
      <TextField
        ref={inputRef}
        label="Year you were born"
        hint="4 numbers, like 1948"
        inputMode="numeric"
        autoComplete="bday-year"
        maxLength={4}
        value={values.born}
        onChange={set("born")}
        error={errors.born}
        inputClassName="tabular max-w-xs"
      />
    ),
  }),
  email: ({ values, set, errors, inputRef }) => ({
    title: "What is your email?",
    intro: "You will use it to sign in. There is no password: each time, we email you a code with 8 numbers.",
    action: "Email me a code",
    field: (
      <TextField
        ref={inputRef}
        label="Email"
        type="email"
        inputMode="email"
        autoComplete="email"
        autoCapitalize="none"
        spellCheck={false}
        value={values.email}
        onChange={set("email")}
        error={errors.email}
      />
    ),
  }),
  verify: ({ values, set, errors, inputRef }) => ({
    title: "Check your email",
    intro: `We sent a code with 6 numbers to ${values.email}. Type it here. It can take a minute to arrive; check your junk mail too.`,
    action: "Make my account",
    field: (
      <TextField
        ref={inputRef}
        label="Code from the email"
        size="code"
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={6}
        value={values.verify}
        onChange={set("verify")}
        error={errors.verify}
        inputClassName="max-w-xs"
      />
    ),
  }),
};
