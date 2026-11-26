import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, deleteMyAccount, getMe, setSignedOutHandler, signUpPatient } from "../api/index.js";
import { provider } from "./providers.js";
import { adoptAccountDisplay } from "../lib/display.js";
import { hasTokens } from "./tokens.js";

/**
 * Who is signed in. status:
 *   loading    checking a saved sign-in on startup
 *   signedOut  show Welcome / Sign in / Join
 *   needsCode  has an account but hasn't entered their care team's code yet (backend: not_registered)
 *   signedIn   user = { id, role, firstName }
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

const toUser = (me) => ({ id: me.id, role: me.role, firstName: me.first_name });

export function AuthProvider({ children }) {
  const [state, setState] = useState({ status: "loading", user: null, notice: null });
  const statusRef = useRef("loading");
  statusRef.current = state.status;

  // useNavigate() changes identity on every route change; keep it in a ref so the startup check
  // below runs once, not on every navigation.
  const navigate = useNavigate();
  const navigateRef = useRef(navigate);
  navigateRef.current = navigate;

  // Wherever they were (Help is open to everyone), signing out lands on Welcome, where the notice shows.
  const signedOut = useCallback((notice = null) => {
    provider.signOut();
    setState({ status: "signedOut", user: null, notice });
    navigateRef.current("/welcome", { replace: true });
  }, []);

  /** Ask the backend who this token belongs to. */
  const check = useCallback(async () => {
    if (!hasTokens()) {
      setState((s) => ({ status: "signedOut", user: null, notice: s.notice }));
      return "signedOut";
    }
    try {
      const me = await getMe();
      adoptAccountDisplay(me.display); // text size and colours follow the person
      setState({ status: "signedIn", user: toUser(me), notice: null });
      return "signedIn";
    } catch (error) {
      if (error instanceof ApiError && error.code === "not_registered") {
        setState({ status: "needsCode", user: null, notice: null });
        return "needsCode";
      }
      if (error instanceof ApiError && error.status === 401) {
        signedOut(error.code === "expired" ? NOTICES.expired : null);
        return "signedOut";
      }
      setState({ status: "offline", user: null, notice: null });
      return "offline";
    }
  }, [signedOut]);

  useEffect(() => {
    // Any API call that comes back 401 ends the sign-in, wherever it happened.
    setSignedOutHandler((error) => {
      if (statusRef.current === "signedOut") return;
      signedOut(error.code === "expired" ? NOTICES.expired : NOTICES.signedOut);
    });
    provider.restore();
    check();
  }, [check, signedOut]);

  const value = useMemo(
    () => ({
      ...state,
      canSignUp: provider.canSignUp,
      canResetPassword: provider.canResetPassword,
      canChangePassword: Boolean(provider.canChangePassword),
      canChangeMfa: Boolean(provider.canChangeMfa),
      canChangeEmail: Boolean(provider.canChangeEmail),
      providerKind: provider.kind,
      retry: check,
      /** Email + password. Resolves to the new status, or { challenge } for the MFA step; throws AuthFailure. */
      async signIn(credentials) {
        const result = await provider.signIn(credentials);
        if (result?.challenge) return result;
        return check();
      },
      /** First-time MFA: resolves to the challenge with the key to add to an authenticator app. */
      setupMfa: (challenge) => provider.setupMfa(challenge),
      /** The 6-digit code for the MFA step. Resolves to the new status; throws AuthFailure. */
      async answerChallenge(challenge, code) {
        await provider.answerChallenge(challenge, code);
        return check();
      },
      /** Signed in: { currentPassword, newPassword }. Throws AuthFailure (wrong_current_password, weak_password...). */
      changePassword: (details) => provider.changePassword(details),
      /** New authenticator app, step 1: { password, code from the current app }. Resolves to { secret }. */
      startMfaChange: (details) => provider.startMfaChange(details),
      /** Step 2: a code from the new app. After this only the new app works. */
      finishMfaChange: (code) => provider.finishMfaChange(code),
      /** New email, step 1: Cognito sends a 6-digit code to it. Throws AuthFailure (email_in_use, bad_email...). */
      changeEmail: (email) => provider.changeEmail(email),
      /** Step 2: the code from that email. Resolves to the new email, which is now the one they sign in with. */
      confirmEmail: (code) => provider.confirmEmail(code),
      resendEmailCode: () => provider.resendEmailCode(),
      signUp: (details) => provider.signUp(details),
      confirmSignUp: (details) => provider.confirmSignUp(details),
      resendCode: (details) => provider.resendCode(details),
      forgotPassword: (details) => provider.forgotPassword(details),
      confirmForgotPassword: (details) => provider.confirmForgotPassword(details),
      /** Redeem the care team's code. Throws ApiError (invalid_code, code_used, code_expired...). */
      async finishSignUp(details) {
        try {
          const me = await signUpPatient(details);
          setState({ status: "signedIn", user: toUser(me), notice: null });
        } catch (error) {
          if (error instanceof ApiError && error.code === "already_registered") {
            await check();
            return;
          }
          throw error;
        }
      },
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
    [state, check, signedOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}
