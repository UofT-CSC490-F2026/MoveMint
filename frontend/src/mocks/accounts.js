// Fictional demo accounts and referral codes for mock mode (VITE_USE_MOCKS, the default).
// "Margaret" is not a real patient. Anything typed here stays in this browser tab.

export const MOCK_HINT = {
  email: "margaret@example.com",
  freeEmail: "june@example.com",
  code: "DEMO2026",
};

// Referral codes: DEMO2026 always works in mock mode; the others show each error.
export const MOCK_CODES = {
  DEMO2026: "ok",
  USED2026: "code_used",
  OLD20260: "code_expired",
};

// Emailed invites (/join#invite=CODE). Only the email each was sent to can use it. JOIN2026 is a new
// patient; BACK2026 is for Margaret, who already has an account (sign in first, then she joins Lee).
export const MOCK_INVITES = {
  JOIN2026: { firstName: "Grace", email: "grace@example.com", clinician: "Lee" },
  BACK2026: { firstName: "Margaret", email: "margaret@example.com", clinician: "Lee" },
};

// Accounts that exist before anyone signs up. Everyone signs in with an email code: any 6 digits work.
export const MOCK_ACCOUNTS = {
  "margaret@example.com": { sub: "mock-margaret", confirmed: true },
  "june@example.com": { sub: "mock-june", confirmed: true },
  "lee@example.com": { sub: "mock-lee", confirmed: true },
};

// Profiles in our database (users table), by Cognito sub. June has a free account: no care team.
export const MOCK_PROFILES = {
  "mock-margaret": {
    id: "00000000-0000-4000-8000-000000000001",
    role: "patient",
    first_name: "Margaret",
    tier: "care_team",
    trainingConsent: false,
  },
  "mock-june": {
    id: "00000000-0000-4000-8000-000000000003",
    role: "patient",
    first_name: "June",
    tier: "free",
    trainingConsent: false,
  },
  "mock-lee": { id: "00000000-0000-4000-8000-000000000002", role: "clinician", first_name: "Lee" },
};
