// Fictional demo accounts and referral codes for mock mode (VITE_USE_MOCKS, the default).
// "Margaret" is not a real patient. Anything typed here stays in this browser tab.

export const MOCK_HINT = {
  email: "margaret@example.com",
  code: "DEMO2026",
};

// Referral codes: DEMO2026 always works in mock mode; the others show each error.
export const MOCK_CODES = {
  DEMO2026: "ok",
  USED2026: "code_used",
  OLD20260: "code_expired",
};

// Accounts that exist before anyone signs up. Any password works for them.
export const MOCK_ACCOUNTS = {
  "margaret@example.com": { sub: "mock-margaret", confirmed: true, anyPassword: true },
  // Clinicians sign in with a second step: any 6-digit code works in mock mode.
  "lee@example.com": { sub: "mock-lee", confirmed: true, anyPassword: true, mfa: "app" },
};

// Profiles in our database (users table), by Cognito sub.
export const MOCK_PROFILES = {
  "mock-margaret": { id: "00000000-0000-4000-8000-000000000001", role: "patient", first_name: "Margaret" },
  "mock-lee": { id: "00000000-0000-4000-8000-000000000002", role: "clinician", first_name: "Lee" },
};
