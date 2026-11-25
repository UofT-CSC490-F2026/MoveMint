// How people sign in. Three interchangeable providers, picked from the environment:
//   mock     VITE_USE_MOCKS (default): fake accounts in this tab, no backend needed
//   cognito  VITE_USE_MOCKS=false + VITE_COGNITO_REGION + VITE_COGNITO_CLIENT_ID: the real user pool
//   dev      VITE_USE_MOCKS=false + VITE_DEV_TOKEN: one fixed token from the backend's dev stand-in
// Each one only handles accounts and passwords. Who the person is in MoveMint (patient or clinician,
// first name) always comes from GET /api/me.
//
// Sign-in with a second step (MFA, for clinicians): signIn() then resolves to { challenge } instead of
// signing in. challenge.kind is "code" (type the 6-digit code from the authenticator app, or the text)
// or "setup" (first time: add MoveMint to an authenticator app with setupMfa(), then type its code).
// answerChallenge(challenge, code) finishes signing in.
import { loadMockAccounts, mockToken, saveMockAccounts } from "../mocks/accountStore.js";
import { clearTokens, getAccessToken, saveTokens, setRefresher } from "./tokens.js";

const env = import.meta.env;
const USE_MOCKS = env.VITE_USE_MOCKS !== "false";
export const PASSWORD_MIN_LENGTH = 10;

/** A sign-in problem with a code the screens switch on, and a plain-language message. */
export class AuthFailure extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

const MESSAGES = {
  wrong_password: "That email or password didn't match. Check them and try again.",
  not_confirmed: "Please check your email for the 6-digit code first.",
  email_taken: "There is already an account with this email. Try signing in instead.",
  weak_password: `Use a longer password: at least ${PASSWORD_MIN_LENGTH} characters.`,
  wrong_code: "That code didn't match. Check the email and try again.",
  code_expired: "That code has run out. Ask for a new one.",
  too_many: "Too many tries. Wait a few minutes, then try again.",
  network: "We couldn't reach MoveMint. Check that your internet is on, then try again.",
  mfa_required: "This account needs an extra sign-in step that this app doesn't have yet.",
  wrong_mfa_code: "That code didn't match. Type the 6-digit code your app shows now.",
  session_expired: "That took too long. Please sign in again.",
  not_set_up: "Sign-in isn't set up on this computer yet.",
};

const fail = (code) => new AuthFailure(code, MESSAGES[code]);
const normalizeEmail = (email) => email.trim().toLowerCase();
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// ---------------------------------------------------------------------------------------------- mock

const mockProvider = {
  kind: "mock",
  canSignUp: true,
  restore() {},
  async signIn({ email, password }) {
    await wait(300);
    const data = loadMockAccounts();
    const account = data.accounts[normalizeEmail(email)];
    if (!account || (!account.anyPassword && account.password !== password)) throw fail("wrong_password");
    if (!account.confirmed) throw fail("not_confirmed");
    if (account.mfa) return { challenge: { kind: "code", via: account.mfa, email: normalizeEmail(email) } };
    saveTokens({ accessToken: mockToken(account.sub), email: normalizeEmail(email) });
    return undefined;
  },
  async setupMfa(challenge) {
    return { ...challenge, secret: "JBSWY3DPEHPK3PXP" };
  },
  async answerChallenge(challenge, code) {
    await wait(300);
    if (!/^\d{6}$/.test(code.trim())) throw fail("wrong_mfa_code"); // mock: any 6 digits
    const account = loadMockAccounts().accounts[challenge.email];
    saveTokens({ accessToken: mockToken(account.sub), email: challenge.email });
  },
  async signUp({ email, password }) {
    await wait(300);
    const data = loadMockAccounts();
    const key = normalizeEmail(email);
    if (data.accounts[key]) throw fail("email_taken");
    if (password.length < PASSWORD_MIN_LENGTH) throw fail("weak_password");
    data.accounts[key] = { sub: `mock-${crypto.randomUUID()}`, password, confirmed: false };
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
  async resendCode() {
    await wait(300);
  },
  canResetPassword: true,
  /** After the backend deleted their MoveMint data: remove the sign-in itself. */
  async deleteLogin() {
    const data = loadMockAccounts();
    const sub = (await getAccessToken())?.replace("mock:", "");
    for (const [email, account] of Object.entries(data.accounts)) if (account.sub === sub) delete data.accounts[email];
    saveMockAccounts(data);
  },
  async forgotPassword() {
    await wait(300); // like Cognito, says nothing about whether the account exists
  },
  async confirmForgotPassword({ email, code, password }) {
    await wait(300);
    if (!/^\d{6}$/.test(code)) throw fail("wrong_code"); // mock: any 6 digits
    if (password.length < PASSWORD_MIN_LENGTH) throw fail("weak_password");
    const data = loadMockAccounts();
    const account = data.accounts[normalizeEmail(email)];
    if (!account) throw fail("wrong_code");
    account.password = password;
    account.anyPassword = false;
    saveMockAccounts(data);
  },
  signOut() {
    clearTokens();
  },
};

// ------------------------------------------------------------------------------------------- cognito

// Cognito's public sign-in API (no AWS credentials needed, only the app client ID). The app client
// must have no secret and allow USER_PASSWORD_AUTH and REFRESH_TOKEN_AUTH; usernames are emails.
// Not yet tried against a real pool: the cloud track creates it in Terraform.
function cognitoProvider(region, clientId) {
  const endpoint = `https://cognito-idp.${region}.amazonaws.com/`;

  // inChallenge: during the MFA step a NotAuthorizedException means the 3-minute session ran out.
  async function call(action, body, { withClient = true, inChallenge = false } = {}) {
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
    const type = String(data.__type ?? "").split("#").pop();
    if (inChallenge && type === "NotAuthorizedException") throw fail("session_expired");
    if (inChallenge && (type === "CodeMismatchException" || type === "EnableSoftwareTokenMFAException")) {
      throw fail("wrong_mfa_code");
    }
    const code =
      {
        NotAuthorizedException: "wrong_password",
        UserNotFoundException: "wrong_password", // don't reveal which emails have accounts
        UserNotConfirmedException: "not_confirmed",
        UsernameExistsException: "email_taken",
        InvalidPasswordException: "weak_password",
        CodeMismatchException: "wrong_code",
        ExpiredCodeException: "code_expired",
        LimitExceededException: "too_many",
        TooManyRequestsException: "too_many",
        TooManyFailedAttemptsException: "too_many",
      }[type] ?? "network";
    throw fail(code);
  }

  const toTokens = (result, email, refreshToken) => ({
    accessToken: result.AccessToken,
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
    restore() {},
    async signIn({ email, password }) {
      const username = normalizeEmail(email);
      const data = await call("InitiateAuth", {
        AuthFlow: "USER_PASSWORD_AUTH",
        AuthParameters: { USERNAME: username, PASSWORD: password },
      });
      const challenge = {
        SOFTWARE_TOKEN_MFA: { kind: "code", via: "app" },
        SMS_MFA: { kind: "code", via: "sms", destination: data.ChallengeParameters?.CODE_DELIVERY_DESTINATION },
        MFA_SETUP: { kind: "setup", via: "app" },
      }[data.ChallengeName];
      if (data.ChallengeName && !challenge) throw fail("mfa_required");
      if (challenge) return { challenge: { ...challenge, name: data.ChallengeName, session: data.Session, email: username } };
      saveTokens(toTokens(data.AuthenticationResult, username));
      return undefined;
    },
    /** First-time MFA: the key to add to an authenticator app. Resolves to the challenge with secret. */
    async setupMfa(challenge) {
      const data = await call("AssociateSoftwareToken", { Session: challenge.session },
        { withClient: false, inChallenge: true });
      return { ...challenge, secret: data.SecretCode, session: data.Session };
    },
    async answerChallenge(challenge, code) {
      let { session, name } = challenge;
      if (challenge.kind === "setup") {
        const verified = await call("VerifySoftwareToken", { Session: session, UserCode: code.trim(),
          FriendlyDeviceName: "MoveMint" }, { withClient: false, inChallenge: true });
        if (verified.Status !== "SUCCESS") throw fail("wrong_mfa_code");
        session = verified.Session;
        name = "MFA_SETUP";
      }
      const responses = { USERNAME: challenge.email };
      if (name === "SOFTWARE_TOKEN_MFA") responses.SOFTWARE_TOKEN_MFA_CODE = code.trim();
      if (name === "SMS_MFA") responses.SMS_MFA_CODE = code.trim();
      const data = await call("RespondToAuthChallenge", { ChallengeName: name, Session: session,
        ChallengeResponses: responses }, { inChallenge: true });
      if (!data.AuthenticationResult) throw fail("mfa_required");
      saveTokens(toTokens(data.AuthenticationResult, challenge.email));
    },
    async signUp({ email, password }) {
      const username = normalizeEmail(email);
      const data = await call("SignUp", {
        Username: username,
        Password: password,
        UserAttributes: [{ Name: "email", Value: username }],
      });
      return { needsConfirmation: !data.UserConfirmed };
    },
    async confirmSignUp({ email, code }) {
      await call("ConfirmSignUp", { Username: normalizeEmail(email), ConfirmationCode: code.trim() });
    },
    async resendCode({ email }) {
      await call("ResendConfirmationCode", { Username: normalizeEmail(email) });
    },
    canResetPassword: true,
    /** After the backend deleted their MoveMint data: remove the Cognito login with their own token. */
    async deleteLogin() {
      await call("DeleteUser", { AccessToken: await getAccessToken() }, { withClient: false });
    },
    async forgotPassword({ email }) {
      await call("ForgotPassword", { Username: normalizeEmail(email) });
    },
    async confirmForgotPassword({ email, code, password }) {
      await call("ConfirmForgotPassword", {
        Username: normalizeEmail(email),
        ConfirmationCode: code.trim(),
        Password: password,
      });
    },
    signOut() {
      clearTokens();
    },
  };
}

// ----------------------------------------------------------------------------------------------- dev

// The backend's local stand-in has no passwords: `python -m backend.app.dev_auth token <sub>` makes a
// token for one person. "Sign in" uses it again; "Sign out" sets it aside for this tab.
const DEV_SIGNED_OUT = "movemint.devSignedOut";

function devProvider(token) {
  const signedOutHere = () => {
    try {
      return sessionStorage.getItem(DEV_SIGNED_OUT) === "1";
    } catch {
      return false;
    }
  };
  const markSignedOut = (value) => {
    try {
      if (value) sessionStorage.setItem(DEV_SIGNED_OUT, "1");
      else sessionStorage.removeItem(DEV_SIGNED_OUT);
    } catch {
      // ignore
    }
  };
  return {
    kind: "dev",
    canSignUp: false, // make a token for a new sub instead; the app then asks for the referral code
    restore() {
      if (!signedOutHere()) saveTokens({ accessToken: token, email: "dev token" });
    },
    async signIn() {
      markSignedOut(false);
      saveTokens({ accessToken: token, email: "dev token" });
    },
    async signUp() {
      throw fail("not_set_up");
    },
    async confirmSignUp() {
      throw fail("not_set_up");
    },
    async resendCode() {},
    canResetPassword: false,
    async deleteLogin() {}, // the dev stand-in has no logins to delete
    async forgotPassword() {
      throw fail("not_set_up");
    },
    async confirmForgotPassword() {
      throw fail("not_set_up");
    },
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
  return { kind: "none", canSignUp: false, canResetPassword: false, restore() {}, signIn: nope, signUp: nope,
    confirmSignUp: nope, resendCode: nope, forgotPassword: nope, confirmForgotPassword: nope, signOut: clearTokens };
}

function pickProvider() {
  if (USE_MOCKS) return mockProvider;
  if (env.VITE_COGNITO_REGION && env.VITE_COGNITO_CLIENT_ID) {
    return cognitoProvider(env.VITE_COGNITO_REGION, env.VITE_COGNITO_CLIENT_ID);
  }
  if (env.VITE_DEV_TOKEN) return devProvider(env.VITE_DEV_TOKEN);
  return notSetUpProvider();
}

export const provider = pickProvider();
