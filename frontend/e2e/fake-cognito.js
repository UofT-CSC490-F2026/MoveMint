// An in-memory Cognito user pool, answering the app's calls to cognito-idp through Playwright's routing.
// It speaks Cognito's JSON API (X-Amz-Target) for what providers.js uses, signs tokens with e2e/.keys
// (the backend trusts their JWKS), and "emails" each code into a mailbox the tests read.
import { createSign, randomInt, randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { CLIENT_ID, ISSUER, KEYS_DIR, REGION } from "./env.js";

const ENDPOINT = `https://cognito-idp.${REGION}.amazonaws.com/`;
const TOKEN_SECONDS = 3600;
const MAX_WRONG_CODES = 3; // then the sign-in session ends, like Cognito's
const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "content-type, x-amz-target, x-amz-user-agent",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

// e2e/server.py writes them when the backend starts, after the test files are loaded.
let key;
const signingKey = () =>
  (key ??= {
    pem: readFileSync(`${KEYS_DIR}/private.pem`, "utf8"),
    kid: JSON.parse(readFileSync(`${KEYS_DIR}/jwks.json`, "utf8")).keys[0].kid,
  });

const b64 = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
function jwt(claims) {
  const { pem, kid } = signingKey();
  const body = `${b64({ alg: "RS256", kid, typ: "JWT" })}.${b64(claims)}`;
  return `${body}.${createSign("RSA-SHA256").update(body).sign(pem, "base64url")}`;
}
const digits = (n) => String(randomInt(10 ** n)).padStart(n, "0");

/** Cognito's error answer: { __type, message }, HTTP 400. */
class CognitoError extends Error {
  constructor(type, message = type) {
    super(message);
    this.type = type;
  }
}

/** Emails the pool sent, newest last: { to, code, kind: "sign-in" | "sign-up" | "verify-email" }. */
export class Mailbox {
  messages = [];
  send(to, kind, code) {
    this.messages.push({ to, kind, code });
  }
  lastCode(email, kind) {
    const found = this.messages.findLast((m) => m.to === email.toLowerCase() && (!kind || m.kind === kind));
    if (!found) throw new Error(`No ${kind ?? ""} code emailed to ${email}`);
    return found.code;
  }
}

export class FakeCognito {
  users = new Map(); // email -> { sub, email, confirmed, pendingEmail? }
  sessions = new Map(); // session -> { email, code, wrong, expired, kind: "otp" | "sign-up" }
  tokens = new Map(); // access or refresh token -> sub
  deleted = []; // emails whose login was deleted (DeleteUser)
  calls = []; // X-Amz-Target action names, in order
  codes = new Map(); // email -> { code, expired } for sign-up and email changes
  mailbox = new Mailbox();

  /** An account that already exists in the pool, confirmed (e.g. one made by db_helper's world). */
  addUser({ email, sub }) {
    this.users.set(email.toLowerCase(), { sub, email: email.toLowerCase(), confirmed: true });
  }

  /** The newest sign-in code for this email runs out (ExpiredCodeException). */
  expireCode(email) {
    for (const s of this.sessions.values()) if (s.email === email.toLowerCase()) s.codeExpired = true;
    const pending = this.codes.get(email.toLowerCase());
    if (pending) pending.expired = true;
  }

  /** Every sign-in session for this email ends (NotAuthorizedException: only a new code helps). */
  endSessions(email) {
    for (const s of this.sessions.values()) if (s.email === email.toLowerCase()) s.ended = true;
  }

  /** Route the pool's endpoint for a page or a browser context. */
  async install(target) {
    await target.route(ENDPOINT, async (route) => {
      const request = route.request();
      if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers: CORS });
      const action = request.headers()["x-amz-target"].split(".").pop();
      this.calls.push(action);
      let status = 200;
      let body;
      try {
        body = this[action](request.postDataJSON());
      } catch (error) {
        if (!(error instanceof CognitoError)) throw error;
        status = 400;
        body = { __type: error.type, message: error.message };
      }
      await route.fulfill({ status, headers: CORS, contentType: "application/x-amz-json-1.1", json: body });
    });
  }

  // ------------------------------------------------------------------------------------------ helpers

  user(email) {
    const user = this.users.get(email.toLowerCase());
    if (!user) throw new CognitoError("UserNotFoundException", "User does not exist.");
    return user;
  }

  userByToken(accessToken) {
    const sub = this.tokens.get(accessToken);
    const user = [...this.users.values()].find((u) => u.sub === sub);
    if (!user) throw new CognitoError("NotAuthorizedException", "Invalid Access Token");
    return user;
  }

  signIn(user) {
    const now = Math.floor(Date.now() / 1000);
    const common = { sub: user.sub, iss: ISSUER, iat: now, auth_time: now, exp: now + TOKEN_SECONDS };
    const access = jwt({ ...common, client_id: CLIENT_ID, token_use: "access", username: user.sub, jti: randomUUID() });
    const id = jwt({ ...common, aud: CLIENT_ID, token_use: "id", email: user.email, email_verified: true });
    const refresh = randomUUID();
    this.tokens.set(access, user.sub).set(refresh, user.sub);
    return {
      AuthenticationResult: {
        AccessToken: access,
        IdToken: id,
        RefreshToken: refresh,
        ExpiresIn: TOKEN_SECONDS,
        TokenType: "Bearer",
      },
    };
  }

  newSession(email, kind, code = null) {
    const session = randomUUID();
    this.sessions.set(session, { email, kind, code, wrong: 0 });
    return session;
  }

  checkCode(entry, code) {
    if (!entry) throw new CognitoError("ExpiredCodeException", "Invalid code provided, please request a code again.");
    if (entry.code !== code) throw new CognitoError("CodeMismatchException", "Invalid code provided.");
    if (entry.expired)
      throw new CognitoError("ExpiredCodeException", "Invalid code provided, please request a code again.");
  }

  // ---------------------------------------------------------------------------- Cognito's API actions

  InitiateAuth({ AuthFlow, AuthParameters, Session }) {
    if (AuthFlow === "REFRESH_TOKEN_AUTH") {
      const sub = this.tokens.get(AuthParameters.REFRESH_TOKEN);
      const user = [...this.users.values()].find((u) => u.sub === sub);
      if (!user) throw new CognitoError("NotAuthorizedException", "Invalid Refresh Token");
      const { RefreshToken, ...rest } = this.signIn(user).AuthenticationResult; // Cognito keeps the old one
      this.tokens.delete(RefreshToken);
      return { AuthenticationResult: rest };
    }
    const user = this.user(AuthParameters.USERNAME);
    if (Session) {
      // Right after ConfirmSignUp: its session signs in without a second code.
      const saved = this.sessions.get(Session);
      if (saved?.kind !== "sign-up" || saved.email !== user.email) throw new CognitoError("NotAuthorizedException");
      this.sessions.delete(Session);
      return this.signIn(user);
    }
    if (!user.confirmed) throw new CognitoError("UserNotConfirmedException", "User is not confirmed.");
    const code = digits(8);
    this.mailbox.send(user.email, "sign-in", code);
    return { ChallengeName: "EMAIL_OTP", Session: this.newSession(user.email, "otp", code) };
  }

  RespondToAuthChallenge({ ChallengeName, Session, ChallengeResponses }) {
    const session = this.sessions.get(Session);
    if (ChallengeName !== "EMAIL_OTP" || session?.kind !== "otp" || session.ended) {
      throw new CognitoError("NotAuthorizedException", "Invalid session for the user, session is expired.");
    }
    if (session.codeExpired) throw new CognitoError("ExpiredCodeException", "Invalid code provided.");
    if (ChallengeResponses.EMAIL_OTP_CODE !== session.code) {
      session.wrong += 1;
      if (session.wrong >= MAX_WRONG_CODES) session.ended = true;
      throw new CognitoError("CodeMismatchException", "Invalid code provided, please try again.");
    }
    this.sessions.delete(Session);
    return this.signIn(this.user(session.email));
  }

  SignUp({ Username }) {
    const email = Username.toLowerCase();
    if (this.users.has(email)) throw new CognitoError("UsernameExistsException", "User already exists");
    const sub = randomUUID();
    this.users.set(email, { sub, email, confirmed: false });
    this.ResendConfirmationCode({ Username: email });
    return { UserConfirmed: false, UserSub: sub };
  }

  ConfirmSignUp({ Username, ConfirmationCode }) {
    const user = this.user(Username);
    this.checkCode(this.codes.get(user.email), ConfirmationCode);
    this.codes.delete(user.email);
    user.confirmed = true;
    return { Session: this.newSession(user.email, "sign-up") };
  }

  ResendConfirmationCode({ Username }) {
    const user = this.user(Username);
    const code = digits(6);
    this.codes.set(user.email, { code });
    this.mailbox.send(user.email, "sign-up", code);
    return {};
  }

  UpdateUserAttributes({ AccessToken, UserAttributes }) {
    const user = this.userByToken(AccessToken);
    const email = UserAttributes.find((a) => a.Name === "email").Value.toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) throw new CognitoError("InvalidParameterException");
    if (this.users.has(email) && this.users.get(email) !== user) {
      throw new CognitoError("AliasExistsException", "An account with the given email already exists.");
    }
    user.pendingEmail = email;
    return this.GetUserAttributeVerificationCode({ AccessToken });
  }

  GetUserAttributeVerificationCode({ AccessToken }) {
    const user = this.userByToken(AccessToken);
    const code = digits(6);
    this.codes.set(user.pendingEmail, { code });
    this.mailbox.send(user.pendingEmail, "verify-email", code);
    return { CodeDeliveryDetails: { DeliveryMedium: "EMAIL", AttributeName: "email" } };
  }

  VerifyUserAttribute({ AccessToken, Code }) {
    const user = this.userByToken(AccessToken);
    this.checkCode(this.codes.get(user.pendingEmail), Code);
    this.codes.delete(user.pendingEmail);
    this.users.delete(user.email);
    user.email = user.pendingEmail;
    delete user.pendingEmail;
    this.users.set(user.email, user);
    return {};
  }

  DeleteUser({ AccessToken }) {
    const user = this.userByToken(AccessToken);
    this.users.delete(user.email);
    this.deleted.push(user.email);
    return {};
  }
}
