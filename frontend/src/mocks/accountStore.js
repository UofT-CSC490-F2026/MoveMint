// Mock "Cognito + users table" for this browser tab. Starts from mocks/accounts.js.
import { MOCK_ACCOUNTS, MOCK_PROFILES } from "@/mocks/accounts.js";

const KEY = "movemint.mock.accounts";
let memory = null;

export function loadMockAccounts() {
  if (memory) return memory;
  try {
    memory = JSON.parse(sessionStorage.getItem(KEY));
  } catch {
    memory = null;
  }
  memory ??= { accounts: structuredClone(MOCK_ACCOUNTS), profiles: structuredClone(MOCK_PROFILES) };
  return memory;
}

export function saveMockAccounts(data) {
  memory = data;
  try {
    sessionStorage.setItem(KEY, JSON.stringify(data));
  } catch {
    // keep in memory only
  }
}

export const mockToken = (sub) => `mock:${sub}`;
export const subFromMockToken = (token) => (token?.startsWith("mock:") ? token.slice(5) : null);
