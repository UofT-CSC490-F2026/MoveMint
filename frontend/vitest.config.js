// Tests: npm test. They render the whole app in jsdom and click through it like a person would,
// in mock mode by default; tests of the real API stub fetch and set VITE_USE_MOCKS=false.
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Every machine runs the tests in the same time zone, so dates and the browser's zone (sent at
// sign-up) don't depend on whose laptop it is. Set before the test workers start, which inherit it.
process.env.TZ = "America/Toronto";

export default defineConfig({
  plugins: [react()],
  test: {
    // Keep local .env.local (real API mode) from changing the default test fixtures.
    // Individual API tests opt into real mode with vi.stubEnv.
    env: { VITE_USE_MOCKS: "true" },
    environment: "jsdom",
    setupFiles: ["./test/setup.js"],
    include: ["test/**/*.test.jsx"],
    testTimeout: 20000,
  },
});
