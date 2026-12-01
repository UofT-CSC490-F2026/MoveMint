import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ApiError,
  acceptClinicianInvite,
  deleteMyAccount,
  getMe,
  getMyClinic,
  getMyClinicianInvite,
  setSignedOutHandler,
  signUpFree,
  signUpPatient,
} from "@/api/index.js";
import { provider } from "@/auth/providers.js";
import { adoptAccountDisplay } from "@/lib/display.js";
import { hasTokens } from "@/auth/tokens.js";
import { clearSpeechCache } from "@/lib/speech/speech.js";
import { clearPersonalData, setStorageUser } from "@/lib/storage.js";

/**
 * Who is signed in. status:
 *   loading    checking a saved sign-in on startup
 *   signedOut  show Welcome / Sign in / Join
 *   needsCode  has an account but hasn't entered their care team's code yet (backend: not_registered)
 *   needsInviteAccept  has a sign-in but no account, and a clinic invited their email: invite = what it says
 *   noClinic   a clinician no longer in any clinic (removed): user is set, but they can reach nothing
 *   signedIn   user = { id, role, firstName, clinic } (clinic: { id, name, myRole }, clinicians only);
 *              patients also have tier ("free": no care team, "care_team") and trainingConsent
 *   offline    couldn't reach MoveMint to check; offer "Try again"
 * notice: a plain message for the Welcome screen after being signed out ("Your session ended...").
 */
const AuthContext = createContext(null);

export const NOTICES = {
  expired: "You were signed out to keep your information safe. Please sign in again.",
  idle: "You were signed out because the app was not used for a while. Please sign in again.",
  signedOut: "You are signed out.",
  deleted: "Your account and information were deleted. Thank you for using MoveMint.",
};

// smsEnabled: whether texts can be chosen anywhere (NOTIFY_SMS); off when the answer doesn't say.
// tier: patients only. A patient whose answer doesn't say has a care team (the safe wording: never claims
// nobody is told when someone is).
const toUser = (me) => ({
  id: me.id,
  role: me.role,
  firstName: me.first_name,
  smsEnabled: Boolean(me.smsEnabled),
  ...(me.role === "patient" ? { tier: me.tier ?? "care_team", trainingConsent: Boolean(me.trainingConsent) } : {}),
});

export function AuthProvider({ children }) {
  const [state, setState] = useState({ status: "loading", user: null, notice: null, invite: null });
  const statusRef = useRef("loading");
  statusRef.current = state.status;
  // While check() runs it handles its own 401s, so the global 401 handler below stays out of the way.
  const checking = useRef(0);

  // useNavigate() changes identity on every route change; keep it in a ref so the startup check
  // below runs once, not on every navigation.
  const navigate = useNavigate();
  const navigateRef = useRef(navigate);
  navigateRef.current = navigate;

  // Wherever they were (Help is open to everyone), signing out lands on Welcome, where the notice shows.
  // Shared devices: nothing about the last person stays (see lib/storage.js for what's kept and why).
  const signedOut = useCallback((notice = null) => {
    provider.signOut();
    clearPersonalData();
    clearSpeechCache();
    setState({ status: "signedOut", user: null, notice });
    navigateRef.current("/welcome", { replace: true });
  }, []);

  /** Someone is in: their device choices (lib/storage.js perUser keys) are read under their id from now on. */
  const enter = useCallback((status, user) => {
    setStorageUser(user.id);
    setState({ status, user, notice: null, invite: null });
  }, []);

  /** Ask the backend who this token belongs to. */
  const check = useCallback(async () => {
    if (!hasTokens()) {
      setState((s) => ({ status: "signedOut", user: null, notice: s.notice }));
      return "signedOut";
    }
    checking.current += 1;
    try {
      const me = await getMe();
      adoptAccountDisplay(me.display); // text size and colours follow the person
      const user = toUser(me);
      if (user.role === "clinician") {
        try {
          user.clinic = await getMyClinic();
        } catch (error) {
          if (error instanceof ApiError && error.code === "no_clinic") {
            enter("noClinic", user);
            return "noClinic";
          }
          if (error instanceof ApiError && error.status === 401) throw error;
          // Only the Team page and its nav need it; every clinician endpoint still checks the clinic itself.
          user.clinic = null;
        }
      }
      enter("signedIn", user);
      return "signedIn";
    } catch (error) {
      if (error instanceof ApiError && error.code === "not_registered") {
        // A clinic's invitation to this email comes first: a clinician never needs a patient's code.
        const found = await getMyClinicianInvite().catch(() => null);
        const invite = found?.clinicName ? found : null;
        const status = invite ? "needsInviteAccept" : "needsCode";
        setState({ status, user: null, notice: null, invite });
        return status;
      }
      if (error instanceof ApiError && error.status === 401) {
        // A token the backend rejects: clear it. Reopening the app with one that wasn't expired (revoked)
        // needs no message; while signing in, or for an expired one, say why they're back on Welcome.
        const quiet = statusRef.current === "loading" && error.code !== "expired";
        signedOut(quiet ? null : NOTICES.expired);
        return "signedOut";
      }
      setState({ status: "offline", user: null, notice: null });
      return "offline";
    } finally {
      checking.current -= 1;
    }
  }, [enter, signedOut]);

  useEffect(() => {
    // Any other API call that comes back 401 ends the sign-in, wherever it happened.
    setSignedOutHandler((error) => {
      if (statusRef.current === "signedOut" || checking.current > 0) return;
      signedOut(error.code === "expired" ? NOTICES.expired : NOTICES.signedOut);
    });
    provider.restore();
    check();
  }, [check, signedOut]);

  const value = useMemo(
    () => ({
      ...state,
      canSignUp: provider.canSignUp,
      canSignUpFree: Boolean(provider.canSignUpFree),
      canChangeEmail: Boolean(provider.canChangeEmail),
      providerKind: provider.kind,
      retry: check,
      /**
       * Sign in, step 1: email a 6-digit code. Resolves to { pending } (pass it to finishSignIn), or
       * { status } when the provider signs in straight away (the dev token). Throws AuthFailure.
       */
      async startSignIn(details) {
        const pending = await provider.sendSignInCode(details);
        if (pending) return { pending };
        return { status: await check() };
      },
      /** Sign in, step 2: the code from the email. Resolves to the new status; throws AuthFailure. */
      async finishSignIn(pending, code) {
        await provider.confirmSignInCode(pending, code);
        return check();
      },
      /** New email, step 1: Cognito sends a 6-digit code to it. Throws AuthFailure (email_in_use, bad_email...). */
      changeEmail: (email) => provider.changeEmail(email),
      /** Step 2: the code from that email. Resolves to the new email, which is now the one they sign in with. */
      confirmEmail: (code) => provider.confirmEmail(code),
      resendEmailCode: () => provider.resendEmailCode(),
      /** Joining: { email }. Makes the account and emails a code. Resolves to { needsConfirmation }. */
      signUp: (details) => provider.signUp(details),
      /** Joining: { email, code } from that email. */
      confirmSignUp: (details) => provider.confirmSignUp(details),
      /** Right after confirmSignUp: signs in without a second code. Resolves to the new status. */
      async signInAfterSignUp(details) {
        await provider.signInAfterSignUp(details);
        return check();
      },
      resendCode: (details) => provider.resendCode(details),
      /** Accept the clinic's invitation (status needsInviteAccept). Throws ApiError (invite_expired...). */
      async acceptInvite() {
        await acceptClinicianInvite();
        return check();
      },
      /** Redeem the care team's code. Throws ApiError (invalid_code, code_used, code_expired...). */
      async finishSignUp(details) {
        try {
          const me = await signUpPatient(details);
          enter("signedIn", toUser(me));
        } catch (error) {
          if (error instanceof ApiError && error.code === "already_registered") {
            await check();
            return;
          }
          throw error;
        }
      },
      /**
       * A free account, no code: { firstName, birthYear, selfCheck, trainingConsent }. Throws ApiError
       * (see_doctor_first, too_many_signups...).
       */
      async finishFreeSignUp(details) {
        try {
          const me = await signUpFree(details);
          setState({ status: "signedIn", user: toUser(me), notice: null });
        } catch (error) {
          if (error instanceof ApiError && error.code === "already_registered") {
            await check();
            return;
          }
          throw error;
        }
      },
      /** After the account changed on the server (consent, joining a clinician): the same answer as getMe(). */
      updateUser: (me) =>
        setState((s) =>
          s.user ? { ...s, user: { ...s.user, ...toUser({ ...me, smsEnabled: s.user.smsEnabled }) } } : s,
        ),
      signOut: (notice = NOTICES.signedOut) => signedOut(notice),
      /**
       * Delete the patient's account: their MoveMint data first (throws ApiError if that fails, so nothing
       * is half-done), then their login. If removing the login fails, the data is still gone; they're
       * signed out either way, and signing in again would only ask for a new care-team code.
       */
      async deleteAccount() {
        await deleteMyAccount();
        try {
          await provider.deleteLogin?.();
        } catch {
          // the data is deleted; the leftover login has nothing behind it
        }
        signedOut(NOTICES.deleted);
      },
      clearNotice: () => setState((s) => ({ ...s, notice: null })),
    }),
    [state, check, enter, signedOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

/** Whether someone is signed in; false outside <AuthProvider> (screens that also work signed out). */
export function useSignedIn() {
  return useContext(AuthContext)?.status === "signedIn";
}

/**
 * Whether the signed-in patient has a care team: false only for a free account. Screens word what happens
 * (who is told, who sees it) by this, so nothing says "your care team will be told" when nobody will be.
 * True outside <AuthProvider> and while signed out.
 */
export function useHasCareTeam() {
  return useContext(AuthContext)?.user?.tier !== "free";
}

/** The auth state, or null outside <AuthProvider> (session screens are also rendered on their own). */
export const useOptionalAuth = () => useContext(AuthContext);

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}
