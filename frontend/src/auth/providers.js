// How people sign in. Three interchangeable providers, picked from the environment:
//   mock     VITE_USE_MOCKS (default): fake accounts in this tab, no backend needed
//   cognito  VITE_USE_MOCKS=false + VITE_COGNITO_REGION + VITE_COGNITO_CLIENT_ID: the real user pool
//   dev      VITE_USE_MOCKS=false + VITE_DEV_TOKEN: one fixed token from the backend's dev stand-in
// Each one only handles accounts and sign-in. Who the person is in MoveMint (patient or clinician,
// first name) always comes from GET /api/me.
//
// There are no passwords. Everyone signs in with a 6-digit code sent to their email:
//   sendSignInCode({ email }) emails a code and resolves to a pending sign-in { email, session }
//     (null when the provider signs in straight away, like the dev token);
//   confirmSignInCode(pending, code) checks it and signs in. Sending again starts a new pending sign-in.
// Joining: signUp({ email }) makes the account and emails a code; confirmSignUp({ email, code }) checks
// it; signInAfterSignUp({ email }) then signs in without a second code (Cognito takes the sign-up code
// as the sign-in).
//
// Changing their email: changeEmail(newEmail) asks Cognito to send a code to the new address;
// confirmEmail(code) checks it, and only then is the new email the one they sign in with (the user pool
// keeps the old one until it's confirmed: AttributesRequireVerificationBeforeUpdate = ["email"]).
// resendEmailCode() sends the code again.
import { loadMockAccounts, mockToken, saveMockAccounts, subFromMockToken } from "@/mocks/accountStore.js";
import { clearTokens, getAccessToken, saveTokens, setRefresher, setSignedInEmail } from "@/auth/tokens.js";
import {
  COGNITO_CLIENT_ID,
  COGNITO_REGION,
  DEV_ID_TOKEN,
  DEV_TOKEN,
  OFFER_FREE_ACCOUNTS,
  USE_MOCKS,
} from "@/config.js";
import { KEYS, getItem, removeItem, setItem } from "@/lib/storage.js";
import { OFFLINE } from "@/copy/common.js";

/** A sign-in problem with a code the screens switch on, and a plain-language message. */
export class AuthFailure extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

const MESSAGES = {
  not_confirmed: "Please check your email for the 6-digit code first.",
  email_taken: "There is already an account with this email. Try signing in instead.",
  wrong_code: "That code didn't match. Check the newest email from MoveMint and try again.",
  code_expired: "That code has run out. Ask for a new one.",
  code_stopped: "That code doesn't work any more. Press “Send a new code” and use the newest email.",
  too_many: "Too many tries. Wait a few minutes, then try again.",
  network: OFFLINE,
  unsupported_step: "This account needs a sign-in step this app doesn't have. Please ask your care team for help.",
  sign_in_to_finish: "Your account is ready. Please sign in to finish setting it up.",
  not_set_up: "Sign-in isn't set up on this computer yet.",
  email_in_use: "Another account already uses this email. Use a different one.",
  bad_email: "That doesn't look like an email address. Check it and try again.",
  session_expired: "You were signed out. Please sign in again.",
  sign_up_closed: "MoveMint isn't open for new accounts yet. Ask your care team for a code.",
};

const fail = (code) => new AuthFailure(code, MESSAGES[code]);
const normalizeEmail = (email) => email.trim().toLowerCase();
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// ---------------------------------------------------------------------------------------------- mock

async function mockSignedInAccount() {
  const data = loadMockAccounts();
  const sub = subFromMockToken(await getAccessToken());
  const account = Object.values(data.accounts).find((a) => a.sub === sub);
  if (!account) throw fail("session_expired");
  return { data, account };
}

const mockProvider = {
  kind: "mock",
  canSignUp: true,
  canSignUpFree: true,
  restore() {},
  async sendSignInCode({ email }) {
    await wait(300);
    const key = normalizeEmail(email);
    const account = loadMockAccounts().accounts[key];
    if (account && !account.confirmed) throw fail("not_confirmed");
    // Like Cognito, it says nothing about whether the account exists: the code just won't match.
    return { email: key, session: account ? "mock-session" : null };
  },
  async confirmSignInCode(pending, code) {
    await wait(300);
    const account = loadMockAccounts().accounts[pending.email];
    if (!pending.session || !account || !/^\d{6,8}$/.test(code.trim())) throw fail("wrong_code"); // mock: any 6 digits
    saveTokens({ accessToken: mockToken(account.sub), email: pending.email });
  },
  canChangeEmail: true,
  async changeEmail(newEmail) {
    await wait(300);
    const { data, account } = await mockSignedInAccount();
    const key = normalizeEmail(newEmail);
    if (data.accounts[key] && data.accounts[key] !== account) throw fail("email_in_use");
    account.pendingEmail = key;
    saveMockAccounts(data);
  },
  async confirmEmail(code) {
    await wait(300);
    if (!/^\d{6}$/.test(code.trim())) throw fail("wrong_code"); // mock: any 6 digits
    const { data, account } = await mockSignedInAccount();
    if (!account.pendingEmail) throw fail("code_expired");
    const old = Object.keys(data.accounts).find((email) => data.accounts[email] === account);
    const next = account.pendingEmail;
    delete account.pendingEmail;
    delete data.accounts[old];
    data.accounts[next] = account;
    saveMockAccounts(data);
    setSignedInEmail(next);
    return next;
  },
  async resendEmailCode() {
    await wait(300);
  },
  async signUp({ email }) {
    await wait(300);
    const data = loadMockAccounts();
    const key = normalizeEmail(email);
    if (data.accounts[key]) throw fail("email_taken");
    data.accounts[key] = { sub: `mock-${crypto.randomUUID()}`, confirmed: false };
    saveMockAccounts(data);
    return { needsConfirmation: true };
  },
  async confirmSignUp({ email, code }) {
    await wait(300);
    if (!/^\d{6}$/.test(code)) throw fail("wrong_code"); // mock: any 6 digits
    const data = loadMockAccounts();
    const account = data.accounts[normalizeEmail(email)];
    if (!account) throw fail("wrong_code");
    account.confirmed = true;
    saveMockAccounts(data);
  },
  async signInAfterSignUp({ email }) {
    await wait(300);
    const key = normalizeEmail(email);
    const account = loadMockAccounts().accounts[key];
    if (!account?.confirmed) throw fail("sign_in_to_finish");
    saveTokens({ accessToken: mockToken(account.sub), email: key });
  },
  async resendCode() {
    await wait(300);
  },
  /** After the backend deleted their MoveMint data: remove the sign-in itself. */
  async deleteLogin() {
    const data = loadMockAccounts();
    const sub = (await getAccessToken())?.replace("mock:", "");
    for (const [email, account] of Object.entries(data.accounts)) if (account.sub === sub) delete data.accounts[email];
    saveMockAccounts(data);
  },
  signOut() {
    clearTokens();
  },
};

// ------------------------------------------------------------------------------------------- cognito

// Cognito's public sign-in API (no AWS credentials needed, only the app client ID). Usernames are emails.
// The user pool must allow passwordless sign-in with email codes (Essentials plan, email sent through
// SES, EMAIL_OTP in the sign-in options, MFA off), and the app client must have no secret and allow
// USER_AUTH and REFRESH_TOKEN_AUTH. Not yet tried against a real pool: the cloud track creates it.
function cognitoProvider(region, clientId) {
  const endpoint = `https://cognito-idp.${region}.amazonaws.com/`;
  let pendingEmail = null; // the new email waiting for its code (confirmEmail)
  let signUpSession = null; // { email, session } from ConfirmSignUp, to sign in without a second code

  async function call(action, body, { withClient = true } = {}) {
    let response;
    try {
      response = await fetch(endpoint, {
        method: "POST",
        headers: {
          "Content-Type": "application/x-amz-json-1.1",
          "X-Amz-Target": `AWSCognitoIdentityProviderService.${action}`,
        },
        body: JSON.stringify(withClient ? { ClientId: clientId, ...body } : body),
      });
    } catch {
      throw fail("network");
    }
    const data = await response.json().catch(() => ({}));
    if (response.ok) return data;
    const type = String(data.__type ?? "")
      .split("#")
      .pop();
    const code =
      {
        // A sign-in code's session ran out, or too many wrong codes: only a new code helps.
        NotAuthorizedException: "code_stopped",
        UserNotConfirmedException: "not_confirmed",
        UsernameExistsException: "email_taken",
        AliasExistsException: "email_in_use",
        CodeMismatchException: "wrong_code",
        ExpiredCodeException: "code_expired",
        LimitExceededException: "too_many",
        TooManyRequestsException: "too_many",
        TooManyFailedAttemptsException: "too_many",
      }[type] ?? "network";
    const failure = fail(code);
    failure.type = type; // Cognito's own name for it, for the few calls that need to tell more apart
    throw failure;
  }

  const toTokens = (result, email, refreshToken) => ({
    accessToken: result.AccessToken,
    idToken: result.IdToken, // has the verified email: sent only when redeeming an emailed invite
    refreshToken: result.RefreshToken ?? refreshToken,
    expiresAt: Date.now() + result.ExpiresIn * 1000,
    email,
  });

  setRefresher(async (tokens) => {
    const data = await call("InitiateAuth", {
      AuthFlow: "REFRESH_TOKEN_AUTH",
      AuthParameters: { REFRESH_TOKEN: tokens.refreshToken },
    });
    return toTokens(data.AuthenticationResult, tokens.email, tokens.refreshToken);
  });

  return {
    kind: "cognito",
    canSignUp: true,
    canSignUpFree: OFFER_FREE_ACCOUNTS, // without it, only the allowlist can sign up: a code from their care team
    restore() {},
    async sendSignInCode({ email }) {
      const username = normalizeEmail(email);
      let data;
      try {
        data = await call("InitiateAuth", {
          AuthFlow: "USER_AUTH",
          AuthParameters: { USERNAME: username, PREFERRED_CHALLENGE: "EMAIL_OTP" },
        });
      } catch (failure) {
        // Don't reveal which emails have accounts: carry on, and the code simply won't match.
        if (failure.type === "UserNotFoundException") return { email: username, session: null };
        throw failure;
      }
      if (data.ChallengeName === "SELECT_CHALLENGE" && (data.AvailableChallenges ?? []).includes("EMAIL_OTP")) {
        data = await call("RespondToAuthChallenge", {
          ChallengeName: "SELECT_CHALLENGE",
          Session: data.Session,
          ChallengeResponses: { USERNAME: username, ANSWER: "EMAIL_OTP" },
        });
      }
      if (data.ChallengeName !== "EMAIL_OTP") throw fail("unsupported_step");
      return { email: username, session: data.Session };
    },
    async confirmSignInCode(pending, code) {
      if (!pending.session) throw fail("wrong_code");
      const data = await call("RespondToAuthChallenge", {
        ChallengeName: "EMAIL_OTP",
        Session: pending.session,
        ChallengeResponses: { USERNAME: pending.email, EMAIL_OTP_CODE: code.trim() },
      });
      if (!data.AuthenticationResult) throw fail("unsupported_step");
      saveTokens(toTokens(data.AuthenticationResult, pending.email));
    },
    async signUp({ email }) {
      const username = normalizeEmail(email);
      // No Password: the pool allows passwordless sign-up, and people only ever sign in with email codes.
      let data;
      try {
        data = await call("SignUp", { Username: username, UserAttributes: [{ Name: "email", Value: username }] });
      } catch (failure) {
        // The pre sign-up Lambda refused the email: sign-up is invite-only (app_open_sign_up off). Only here:
        // other calls get the same type when a different trigger fails (the custom email sender, say).
        if (failure.type === "UserLambdaValidationException") throw fail("sign_up_closed");
        throw failure;
      }
      return { needsConfirmation: !data.UserConfirmed };
    },
    async confirmSignUp({ email, code }) {
      const username = normalizeEmail(email);
      const data = await call("ConfirmSignUp", { Username: username, ConfirmationCode: code.trim() });
      signUpSession = data.Session ? { email: username, session: data.Session } : null;
    },
    /** Right after confirmSignUp: Cognito takes the sign-up code as the sign-in, so no second code. */
    async signInAfterSignUp({ email }) {
      const username = normalizeEmail(email);
      const saved = signUpSession?.email === username ? signUpSession.session : null;
      signUpSession = null;
      if (!saved) throw fail("sign_in_to_finish");
      let data;
      try {
        data = await call("InitiateAuth", {
          AuthFlow: "USER_AUTH",
          Session: saved,
          AuthParameters: { USERNAME: username, PREFERRED_CHALLENGE: "EMAIL_OTP" },
        });
      } catch (failure) {
        if (failure.code === "network" && failure.type === undefined) throw failure; // offline: say so
        throw fail("sign_in_to_finish");
      }
      if (!data.AuthenticationResult) throw fail("sign_in_to_finish");
      saveTokens(toTokens(data.AuthenticationResult, username));
    },
    async resendCode({ email }) {
      await call("ResendConfirmationCode", { Username: normalizeEmail(email) });
    },
    canChangeEmail: true,
    async changeEmail(newEmail) {
      try {
        await call(
          "UpdateUserAttributes",
          { AccessToken: await getAccessToken(), UserAttributes: [{ Name: "email", Value: normalizeEmail(newEmail) }] },
          { withClient: false },
        );
      } catch (failure) {
        if (failure.type === "InvalidParameterException") throw fail("bad_email");
        throw failure;
      }
      pendingEmail = normalizeEmail(newEmail);
    },
    async confirmEmail(code) {
      await call(
        "VerifyUserAttribute",
        { AccessToken: await getAccessToken(), AttributeName: "email", Code: code.trim() },
        { withClient: false },
      );
      if (pendingEmail) setSignedInEmail(pendingEmail);
      const email = pendingEmail;
      pendingEmail = null;
      return email;
    },
    async resendEmailCode() {
      await call(
        "GetUserAttributeVerificationCode",
        { AccessToken: await getAccessToken(), AttributeName: "email" },
        { withClient: false },
      );
    },
    /** After the backend deleted their MoveMint data: remove the Cognito login with their own token. */
    async deleteLogin() {
      await call("DeleteUser", { AccessToken: await getAccessToken() }, { withClient: false });
    },
    signOut() {
      clearTokens();
    },
  };
}

// ----------------------------------------------------------------------------------------------- dev

// The backend's local stand-in has no email codes: `python -m backend.app.dev_auth token <sub>` makes a
// token for one person. "Sign in" uses it again; "Sign out" sets it aside for this tab. VITE_DEV_ID_TOKEN
// (optional, `dev_auth token <sub> --id-email <email>`) is sent as the ID token, for accepting an emailed
// clinician invitation, which is matched by verified email.

function devProvider(token) {
  const devIdToken = DEV_ID_TOKEN;
  const signedOutHere = () => getItem(KEYS.devSignedOut) === "1";
  const markSignedOut = (value) => (value ? setItem(KEYS.devSignedOut, "1") : removeItem(KEYS.devSignedOut));
  return {
    kind: "dev",
    canSignUp: false, // make a token for a new sub instead; the app then asks for the referral code
    restore() {
      if (!signedOutHere()) saveTokens({ accessToken: token, idToken: devIdToken, email: "dev token" });
    },
    /** Signs in straight away with the token: no code to type, so nothing is pending. */
    async sendSignInCode() {
      markSignedOut(false);
      saveTokens({ accessToken: token, idToken: devIdToken, email: "dev token" });
      return null;
    },
    async confirmSignInCode() {
      throw fail("not_set_up");
    },
    async signUp() {
      throw fail("not_set_up");
    },
    async confirmSignUp() {
      throw fail("not_set_up");
    },
    async signInAfterSignUp() {
      throw fail("not_set_up");
    },
    async resendCode() {},
    canChangeEmail: false,
    async deleteLogin() {}, // the dev stand-in has no logins to delete
    signOut() {
      markSignedOut(true);
      clearTokens();
    },
  };
}

function notSetUpProvider() {
  const nope = async () => {
    throw fail("not_set_up");
  };
  return {
    kind: "none",
    canSignUp: false,
    canChangeEmail: false,
    changeEmail: nope,
    confirmEmail: nope,
    resendEmailCode: nope,
    restore() {},
    sendSignInCode: nope,
    confirmSignInCode: nope,
    signUp: nope,
    confirmSignUp: nope,
    signInAfterSignUp: nope,
    resendCode: nope,
    signOut: clearTokens,
  };
}

function pickProvider() {
  if (USE_MOCKS) return mockProvider;
  if (COGNITO_REGION && COGNITO_CLIENT_ID) return cognitoProvider(COGNITO_REGION, COGNITO_CLIENT_ID);
  if (DEV_TOKEN) return devProvider(DEV_TOKEN);
  return notSetUpProvider();
}

export const provider = pickProvider();
