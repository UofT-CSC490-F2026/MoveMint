// End-to-end tests: npm run e2e. The real backend on its own movemint_e2e database (reset each run) and
// the app from Vite, signed in through a fake Cognito (e2e/fake-cognito.js). Needs the docker-compose
// Postgres and the backend's Python packages. See README.md, "End-to-end tests".
import { defineConfig, devices } from "@playwright/test";
import { API_PORT, APP_PORT, APP_URL, BACKEND_ENV, CLIENT_ID, PYTHON, REGION } from "./e2e/env.js";

const CI = Boolean(process.env.CI);

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  retries: CI ? 1 : 0,
  workers: CI ? 2 : undefined,
  forbidOnly: CI,
  reporter: CI ? [["github"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: APP_URL,
    timezoneId: "America/Toronto",
    locale: "en-CA",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        // A fake webcam (a test pattern) for the camera session, allowed without a prompt; no sound.
        launchOptions: {
          args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--mute-audio"],
        },
      },
    },
  ],
  webServer: [
    {
      command: `"${PYTHON}" e2e/server.py ${API_PORT}`,
      url: `http://127.0.0.1:${API_PORT}/api/health`,
      env: BACKEND_ENV,
      reuseExistingServer: !CI,
      timeout: 120_000,
    },
    {
      command: `npm run dev -- --port ${APP_PORT} --strictPort`,
      url: APP_URL,
      env: {
        VITE_USE_MOCKS: "false",
        VITE_COGNITO_REGION: REGION,
        VITE_COGNITO_CLIENT_ID: CLIENT_ID,
        VITE_OFFER_FREE_ACCOUNTS: "true",
        API_PROXY_TARGET: `http://127.0.0.1:${API_PORT}`,
      },
      reuseExistingServer: !CI,
      timeout: 120_000,
    },
  ],
});
