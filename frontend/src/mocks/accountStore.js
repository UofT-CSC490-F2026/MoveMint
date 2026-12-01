// Mock "Cognito + users table" for this browser tab. Starts from mocks/accounts.js.
import { MOCK_ACCOUNTS, MOCK_PROFILES } from "@/mocks/accounts.js";

import { KEYS, getJSON, setJSON } from "@/lib/storage.js";
let memory = null;

export function loadMockAccounts() {
  if (memory) return memory;
  memory = getJSON(KEYS.mockAccounts) ?? {
    accounts: structuredClone(MOCK_ACCOUNTS),
    profiles: structuredClone(MOCK_PROFILES),
  };
  return memory;
}

export function saveMockAccounts(data) {
  memory = data;
  setJSON(KEYS.mockAccounts, data); // storage unavailable: kept in memory only
}

export const mockToken = (sub) => `mock:${sub}`;
export const subFromMockToken = (token) => (token?.startsWith("mock:") ? token.slice(5) : null);
