import { useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext.jsx";
import { AuthFailure } from "../auth/providers.js";
import Button from "../components/Button.jsx";
import TextField, { FormError, Notice } from "../components/TextField.jsx";

export const looksLikeEmail = (value) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());

export default function SignIn() {
  const auth = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState(location.state?.email ?? "");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState({});
  const [busy, setBusy] = useState(false);
  const emailRef = useRef(null);
  const passwordRef = useRef(null);
  const devMode = auth.providerKind === "dev";

  async function submit(event) {
    event.preventDefault();
    const found = {};
    if (!devMode) {
      if (!email.trim()) found.email = "Type your email.";
      else if (!looksLikeEmail(email)) found.email = "Check your email. It looks like name@example.com.";
      if (!password) found.password = "Type your password.";
    }
    setErrors(found);
    if (found.email) return emailRef.current?.focus();
    if (found.password) return passwordRef.current?.focus();

    setBusy(true);
    auth.clearNotice();
    try {
      const status = await auth.signIn({ email, password });
      if (status === "needsCode") navigate("/join", { replace: true });
      else if (status === "signedIn") navigate("/", { replace: true });
      else setErrors({ form: "We couldn't reach MoveMint. Check that your internet is on, then try again." });
    } catch (error) {
      if (error instanceof AuthFailure && error.code === "not_confirmed") {
        navigate("/join?step=verify", { state: { email, password, resumeVerify: true } });
        return;
      }
      setErrors({ form: error instanceof AuthFailure ? error.message : "Something went wrong. Please try again." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate aria-labelledby="sign-in-heading" className="flex max-w-3xl flex-col gap-6 md:gap-8">
      <header>
        <h1 id="sign-in-heading" className="text-display font-bold tracking-[-0.02em]">
          Sign in
        </h1>
        <p className="mt-3 text-lead text-ink-soft">Use the email and password you made for MoveMint.</p>
      </header>

      <Notice>{location.state?.notice}</Notice>

      {!devMode && (
        <>
          <TextField
            ref={emailRef}
            label="Email"
            type="email"
            inputMode="email"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            error={errors.email}
          />
          <TextField
            ref={passwordRef}
            label="Password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            error={errors.password}
          />
          {auth.canResetPassword && (
            <Link to="/forgot-password" className="inline-flex min-h-12 items-center self-start text-lead font-bold text-mint underline">
              Forgot your password?
            </Link>
          )}
        </>
      )}

      <FormError>{errors.form}</FormError>

      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Button type="submit" size="hero" disabled={busy} className="sm:min-w-[20rem]">
          {busy ? "Signing in…" : "Sign in"}
        </Button>
        <Button to="/welcome" variant="secondary">
          Back
        </Button>
      </div>

      {auth.canSignUp && (
        <p className="text-lead [text-wrap:pretty]">
          New to MoveMint?{" "}
          <Link to="/join" className="font-bold text-mint underline">
            Start with the code from your care team
          </Link>
          .
        </p>
      )}
    </form>
  );
}
