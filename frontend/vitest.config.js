// Tests: npm test. They render the whole app in jsdom and click through it like a person would,
// in mock mode by default; tests of the real API stub fetch and set VITE_USE_MOCKS=false.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Every machine runs the tests in the same time zone, so dates and the browser's zone (sent at
// sign-up) don't depend on whose laptop it is. Set before the test workers start, which inherit it.
process.env.TZ = "America/Toronto";

// The installed @mediapipe/tasks-vision version, for config.js (each upload says which version made it).
process.env.VITE_TASKS_VISION_VERSION = JSON.parse(
  readFileSync(fileURLToPath(new URL("./node_modules/@mediapipe/tasks-vision/package.json", import.meta.url)), "utf8"),
).version;

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  test: {
    // Keep local .env.local (real API mode) from changing the default test fixtures.
    // Individual API tests opt into real mode with vi.stubEnv.
    env: { VITE_USE_MOCKS: "true" },
    environment: "jsdom",
    setupFiles: ["./test/setup.js"],
    include: ["test/**/*.test.{js,jsx}"],
    testTimeout: 20000,
    // npm run test:coverage. Reports every src file (scripts/summarize_coverage.py reads the json-summary).
    // Only the safety-critical logic has a floor, so restructuring can't quietly lose its tests: fall
    // detection, how the emergency contact is reached, and rep counting.
    coverage: {
      provider: "v8",
      include: ["src/**/*.{js,jsx}"],
      reporter: ["text-summary", "json-summary", "html"],
      // Still write the report when a test fails, so the summary can show the failure.
      reportOnFailure: true,
      thresholds: {
        "{src/lib/pose/counters/*.js,src/lib/pose/counters/shared/abductionCounter.js}": {
          statements: 95,
          branches: 90,
          functions: 100,
          lines: 95,
        },
        // Per file too, so a drop in one isn't hidden by the others.
        "src/lib/pose/fallDetection.js": { statements: 95, branches: 90, functions: 100, lines: 95 },
        "src/lib/contactChannel.js": { statements: 100, branches: 100, functions: 100, lines: 100 },
      },
    },
  },
});
