import { useEffect, useRef, useState } from "react";
import { Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { ApiError, lookupInvite } from "@/api/index.js";
import { useAuth } from "@/auth/AuthContext.jsx";
import Button from "@/components/ui/Button.jsx";
import { ArrowIcon } from "@/components/ui/Icons.jsx";
import { FormError, Notice } from "@/components/ui/TextField.jsx";
import { forgetInvite, takeInvite } from "@/lib/invite.js";
import { looksLikeEmail } from "@/pages/SignIn.jsx";
import { OFFLINE } from "@/copy/common.js";
import PageTitle from "@/components/ui/PageTitle.jsx";
import {
  CODE_ONLY_STEPS,
  FREE_ACCOUNT_STEPS,
  NEW_ACCOUNT_STEPS,
  currentStep,
  finishProblem,
  firstUnanswered,
  nextStep,
  normalizeCode,
  seeDoctorFirst,
  selfCheckOf,
  signInProblem,
  stepProblem,
} from "@/lib/joinFlow.js";
import { SeeDoctorFirst } from "@/components/join/SeeDoctorFirst.jsx";
import { InviteProblem } from "@/components/join/InviteProblem.jsx";
import { JoinCareTeam } from "@/components/join/JoinCareTeam.jsx";
import { STEP_CONTENT } from "@/components/join/steps.jsx";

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
 *
 * Without a code (/join?flow=free, or "I don't have a code"): a free account. The self-check comes first,
 * one Yes/No per screen; a Yes to the red flags stops there ("check with your doctor first", no account).
 * Then name, year of birth, training consent and the email, and the account is made (POST /api/patients/self)
 * with a starter plan from the answers.
 */
// The rules (steps, checks, where errors go) are plain functions in lib/joinFlow.js.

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
  // "code": with the care team's code; "free": a free account. An invite is always a code.
  // A free account needs open sign-up, unless they already signed in (needsCode: their login exists).
  // Someone already signed in without a MoveMint account (needsCode) may always pick a free one, even with
  // open sign-up off: they already got a login (e.g. on the SES allowlist). That's intended.
  const freeAllowed = auth.canSignUpFree || auth.status === "needsCode";
  const [flow, setFlow] = useState(() => (!invite && freeAllowed && params.get("flow") === "free" ? "free" : "code"));
  const stepsFor = (which) =>
    which === "free" ? FREE_ACCOUNT_STEPS : auth.status === "needsCode" ? CODE_ONLY_STEPS : NEW_ACCOUNT_STEPS;
  // Decided once (or when they switch between a code and a free account), so the steps don't change under the
  // person when their account gets made.
  const [steps, setSteps] = useState(() => (invite ? stepsFor("code").filter((s) => s !== "code") : stepsFor(flow)));
  const [accountReady, setAccountReady] = useState(auth.status === "needsCode");
  const [values, setValues] = useState({
    code: invite ?? "",
    name: "",
    born: "",
    email: resume?.email ?? "",
    verify: "",
    redFlags: "",
    fallen: "",
    aid: "",
    chairStand: "",
    trainingConsent: "",
  });
  const [doctor, setDoctor] = useState(false); // a red flag: check with a doctor first
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const [finishing, setFinishing] = useState(false);
  const [sentAgain, setSentAgain] = useState(false);

  // A step in the address that doesn't fit (e.g. after a reload, which forgets what was typed) starts over.
  const step = currentStep({ requested: params.get("step"), steps, values, accountReady, resume: Boolean(resume) });

  const checkInvite = () => {
    setInviteInfo({ status: "checking" });
    lookupInvite(invite)
      .then((info) => {
        setInviteInfo(info);
        if (info.status !== "active") forgetInvite();
        else if (info.firstName) setValues((v) => (v.name ? v : { ...v, name: info.firstName }));
      })
      .catch((error) =>
        setInviteInfo({ status: error instanceof ApiError && error.code === "invalid_code" ? "invalid" : "offline" }),
      );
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
    setSteps(stepsFor("code"));
    setValues((v) => ({ ...v, code: "" }));
    go(stepsFor("code")[0], { replace: true });
  }

  /** "I don't have a code" / "I have a code": the other way to join, keeping what they've typed. */
  function switchFlow(which) {
    const next = stepsFor(which);
    setFlow(which);
    setSteps(next);
    setDoctor(false);
    go(next.find((s) => !(accountReady && ["email", "verify"].includes(s))) ?? next[0], { flow: which });
  }

  const headingRef = useRef(null);
  const inputRef = useRef(null);
  useEffect(() => {
    setErrors((current) => (current.keep ? { ...current, keep: false } : {}));
    setSentAgain(false);
    headingRef.current?.focus();
  }, [step, inviteInfo?.status, doctor]);

  const set = (name) => (event) => setValues((v) => ({ ...v, [name]: event.target.value }));
  const go = (name, { replace = false, error, flow: which = flow } = {}) => {
    if (error) setErrors({ [name]: error, keep: true });
    // The flow stays in the address too, so a reload stays on a free account.
    setParams(which === "free" ? { flow: "free", step: name } : { step: name }, { replace, state: location.state });
  };
  const showError = (field, message) => {
    setErrors({ [field]: message });
    if (field !== "form") inputRef.current?.focus();
  };

  /** Make the account: with the care team's code, or a free one with the self-check. v: the answers so far. */
  async function finish(v = values) {
    setFinishing(true);
    setErrors({});
    try {
      const person = { firstName: v.name.trim(), birthYear: Number(v.born.trim()) };
      if (flow === "free") {
        await auth.finishFreeSignUp({
          ...person,
          selfCheck: selfCheckOf(v),
          trainingConsent: v.trainingConsent === "yes",
        });
      } else await auth.finishSignUp({ ...person, referralCode: normalizeCode(v.code) });
      forgetInvite();
      // Signed in: the app switches to Today.
    } catch (error) {
      setFinishing(false);
      const problem = finishProblem(error, { fromInvite: Boolean(invite) });
      if (problem.invite) {
        forgetInvite();
        setInviteInfo({ status: problem.invite });
      } else if (problem.doctor) setDoctor(true);
      else if (problem.step) go(problem.step, { error: problem.message });
      else setErrors({ form: problem.form, wrongEmail: problem.wrongEmail });
    }
  }

  /** Right after the email code: signed in without a second code, then whatever is still to answer. */
  async function signInNewAccount() {
    const status = await auth.signInAfterSignUp({ email: values.email });
    setAccountReady(true);
    if (status === "needsCode") {
      // Came from Sign in to confirm their email: they haven't answered the rest yet.
      const missing = firstUnanswered(steps, values);
      if (missing) go(missing, { replace: true });
      else await finish();
    } else if (status === "signedIn")
      navigate("/", { replace: true }); // they had already joined
    else if (status !== "signedOut") setErrors({ form: OFFLINE }); // signedOut: already on Welcome, with the reason
  }

  async function submit(event) {
    event.preventDefault();
    if (busy || finishing) return;
    const value = values[step]?.trim?.() ?? "";
    const problem = stepProblem(step, values, looksLikeEmail);
    if (problem) return showError(step, problem);
    setBusy(true);
    try {
      if (step === "email") {
        const { needsConfirmation } = await auth.signUp({ email: values.email });
        // Already confirmed (an admin set it up): nothing to type, so they sign in with a code instead.
        if (!needsConfirmation) {
          return navigate("/sign-in", {
            state: { email: values.email, notice: "Your account is ready. Sign in to finish." },
          });
        }
      }
      if (step === "verify") {
        await auth.confirmSignUp({ email: values.email, code: value });
        return await signInNewAccount();
      }
      const next = nextStep(steps, step, accountReady);
      if (next) go(next);
      else await finish();
    } catch (error) {
      const problem = signInProblem(error);
      if (problem.signIn) setErrors({ form: problem.message, signIn: true });
      else showError(problem.field, problem.message);
    } finally {
      setBusy(false);
    }
  }

  /** A Yes/No question: answered by pressing one, then on to the next step (or the doctor screen). */
  async function answer(choice) {
    if (busy || finishing) return;
    const answered = { ...values, [step]: choice };
    setValues(answered);
    if (seeDoctorFirst(step, choice)) return setDoctor(true);
    const next = nextStep(steps, step, accountReady);
    if (next) go(next);
    else await finish(answered);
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
        <PageTitle ref={headingRef} tabIndex={-1}>
          Opening your invitation…
        </PageTitle>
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

  if (doctor) {
    return (
      <SeeDoctorFirst
        headingRef={headingRef}
        onChangeAnswer={() => setDoctor(false)}
        onHaveCode={() => switchFlow("code")}
      />
    );
  }

  if (finishing) {
    return (
      <section aria-busy="true" className="max-w-3xl">
        <PageTitle ref={headingRef} tabIndex={-1}>
          Setting up your exercises…
        </PageTitle>
        <p className="mt-3 text-lead text-ink-soft" aria-live="polite">
          This takes a few seconds.
        </p>
      </section>
    );
  }

  const isFirst = steps.indexOf(step) === 0;
  const content = STEP_CONTENT[step]({ values, set, errors, inputRef, free: flow === "free" });
  if (inviteInfo && step === steps[0] && inviteInfo.clinician) {
    content.intro = `${inviteInfo.clinician}, your clinician, invited you to MoveMint. ${content.intro ?? "Check your first name, or change it."}`;
  }

  return (
    <form
      onSubmit={submit}
      noValidate
      aria-labelledby="join-heading"
      className="flex max-w-3xl flex-col gap-6 md:gap-8"
    >
      <header>
        <PageTitle id="join-heading" ref={headingRef} tabIndex={-1} className="[text-wrap:balance]">
          {content.title}
        </PageTitle>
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

      {content.choices && (
        <div className="grid gap-4 sm:grid-cols-2">
          {content.choices.map((choice) => (
            <Button
              key={choice.value}
              size="hero"
              variant={values[step] === choice.value ? "primary" : "secondary"}
              aria-pressed={values[step] === choice.value}
              disabled={busy}
              onClick={() => answer(choice.value)}
            >
              {choice.label}
            </Button>
          ))}
        </div>
      )}

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        {!content.choices && (
          <Button type="submit" size="hero" disabled={busy} className="justify-between! sm:min-w-[20rem]">
            <span>{busy ? "Please wait…" : (content.action ?? "Continue")}</span>
            {!busy && <ArrowIcon className="size-10 shrink-0" />}
          </Button>
        )}
        <div className="flex flex-wrap gap-4">
          {step === "code" && !invite && freeAllowed && (
            <Button variant="secondary" onClick={() => switchFlow("free")}>
              I don’t have a code
            </Button>
          )}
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
            <Button variant="secondary" onClick={() => (isFirst || resume ? navigate("/welcome") : navigate(-1))}>
              Back
            </Button>
          )}
        </div>
      </div>
    </form>
  );
}
