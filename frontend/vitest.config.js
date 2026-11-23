// Tests: npm test. They render the whole app in jsdom and click through it like a person would,
// in mock mode by default; tests of the real API stub fetch and set VITE_USE_MOCKS=false.
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: ["./test/setup.js"],
    include: ["test/**/*.test.jsx"],
    testTimeout: 20000,
  },
});
