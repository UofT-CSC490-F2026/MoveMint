import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, getMyBirthYear, redeemReferralCode } from "@/api/index.js";
import { useAuth, useHasCareTeam } from "@/auth/AuthContext.jsx";
import { signedInEmail } from "@/auth/tokens.js";
import Button from "@/components/ui/Button.jsx";
import { ArrowIcon } from "@/components/ui/Icons.jsx";
import TextField, { FormError } from "@/components/ui/TextField.jsx";
import { forgetInvite } from "@/lib/invite.js";
import PageTitle from "@/components/ui/PageTitle.jsx";
import { birthYearProblem, normalizeCode, stepProblem } from "@/lib/joinFlow.js";

/**
 * Signed in already: join a clinician's care team. With an invite, its code; from Settings ("Add my
 * clinician", a free account), they type the code. Asks the year of birth only if they never gave it. The old
 * clinician (if any) no longer sees them; a free account's starter plan stays until the clinician changes it.
 */
export function JoinCareTeam({ code = null, info = null, headingRef, cancelTo = "/" }) {
  const auth = useAuth();
  const navigate = useNavigate();
  // Asked only if they never gave it. If the check is slow, the server says so on Join (birth_year_needed).
  const [needsYear, setNeedsYear] = useState(false);
  const [born, setBorn] = useState("");
  const [typed, setTyped] = useState(""); // the code, when there's no invite
  const [share, setShare] = useState(null); // free accounts: "share" or "fresh"
  const codeRef = useRef(null);
  const hasCareTeam = useHasCareTeam();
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
    if (!code) {
      const problem = stepProblem("code", { code: typed });
      if (problem) {
        setErrors({ code: problem });
        codeRef.current?.focus();
        return;
      }
    }
    if (!hasCareTeam && !share) {
      setErrors({ share: "Choose whether to share your exercises so far." });
      return;
    }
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
      await redeemReferralCode({
        referralCode: code ?? normalizeCode(typed),
        birthYear: needsYear ? Number(born.trim()) : undefined,
        shareHistory: hasCareTeam || share === "share",
      });
      forgetInvite();
      await auth.retry();
      navigate("/", { replace: true });
    } catch (error) {
      if (error instanceof ApiError && error.code === "birth_year_needed") {
        setNeedsYear(true);
        setErrors({ born: error.message });
      } else if (error instanceof ApiError && ["invalid_code", "code_used", "code_expired"].includes(error.code)) {
        setErrors({ code: error.message });
        codeRef.current?.focus();
      } else if (error instanceof ApiError && error.code === "invalid_birth_year") {
        setErrors({ born: error.message });
      } else if (error instanceof ApiError && error.code === "invite_wrong_email") {
        const email = signedInEmail();
        setErrors({
          form: email ? `${error.message} You are signed in as ${email}.` : error.message,
          wrongEmail: true,
        });
      } else {
        setErrors({ form: error.message || "Something went wrong. Please try again." });
      }
    } finally {
      setBusy(false);
    }
  }

  function notNow() {
    forgetInvite();
    navigate(cancelTo, { replace: true });
  }

  return (
    <form
      onSubmit={submit}
      noValidate
      aria-labelledby="care-team-heading"
      className="flex max-w-3xl flex-col gap-6 md:gap-8"
    >
      <header>
        <PageTitle id="care-team-heading" ref={headingRef} tabIndex={-1} className="[text-wrap:balance]">
          {info?.clinician
            ? `Join ${info.clinician}’s care team`
            : code
              ? "Join your new care team"
              : "Add your clinician"}
        </PageTitle>
        {code ? (
          <p className="mt-4 text-lead [text-wrap:pretty]">
            {who} invited you. When you join, {info?.clinician ?? "they"} can see your exercises and progress, and set
            your plan. If someone else looked after you before, they will no longer see your information.
          </p>
        ) : (
          <p className="mt-4 text-lead [text-wrap:pretty]">
            Type the code your clinician gave you. When you join, they can see your exercises and progress, and set your
            plan.{" "}
            {hasCareTeam
              ? "If someone else looked after you before, they will no longer see your information."
              : "You keep your exercises until they change them."}
          </p>
        )}
      </header>

      {!code && (
        <TextField
          ref={codeRef}
          label="Code from your clinician"
          size="code"
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          maxLength={12}
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          error={errors.code}
          inputClassName="max-w-md"
        />
      )}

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

      {!hasCareTeam && (
        <fieldset className="flex flex-col gap-3" aria-describedby={errors.share ? "share-error" : undefined}>
          <legend className="text-lead font-bold">What you’ve done so far</legend>
          {[
            ["share", "Share my exercise history", "They see everything you’ve done with MoveMint."],
            ["fresh", "Start fresh from today", "They only see what you do from today. You still see all of it."],
          ].map(([value, label, hint]) => (
            <label
              key={value}
              className="flex min-h-14 cursor-pointer items-start gap-4 rounded-control border-4 border-ink p-4"
            >
              <input
                type="radio"
                name="share"
                className="mt-1 size-7 shrink-0"
                checked={share === value}
                onChange={() => setShare(value)}
              />
              <span>
                <span className="block text-lead font-bold">{label}</span>
                <span className="block text-body text-ink-soft">{hint}</span>
              </span>
            </label>
          ))}
          {errors.share && (
            <p id="share-error" className="text-lead font-bold text-vermilion">
              {errors.share}
            </p>
          )}
        </fieldset>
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
