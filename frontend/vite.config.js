import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv, searchForWorkspaceRoot } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { visualizer } from "rollup-plugin-visualizer";

// /api goes to the FastAPI backend (uvicorn backend.app.main:app --port 8000) when VITE_USE_MOCKS=false.
// Set API_PROXY_TARGET in .env.local to use another server, e.g. http://127.0.0.1:8490 for data_pipeline/demo/server.py.

// The installed @mediapipe/tasks-vision version, for config.js (each upload says which version made it).
process.env.VITE_TASKS_VISION_VERSION = JSON.parse(
  readFileSync(fileURLToPath(new URL("./node_modules/@mediapipe/tasks-vision/package.json", import.meta.url)), "utf8"),
).version;

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  return {
    // npm run analyze writes dist/stats.html: what's in each chunk and how big it is (gzipped too).
    plugins: [react(), tailwindcss(), env.ANALYZE && visualizer({ filename: "dist/stats.html", gzipSize: true })],
    // Importing anything in src/mocks/ does nothing by itself (its top-level code only builds fake data), so
    // a real-API build, where api/index.js never uses it, can leave all of it out (see api/index.js).
    build: {
      // The oldest browsers MoveMint supports (plan 9.10): what Tailwind CSS v4 needs, so iPads on
      // iPadOS/iOS 16.4 or later (iPad 5th generation, Air 3, mini 5 and newer). Written out so a Vite upgrade
      // can't raise it quietly. Older browsers can't show the styles, whatever this says.
      target: ["chrome111", "edge111", "firefox114", "safari16.4"],
      rolldownOptions: { treeshake: { moduleSideEffects: (id) => !/[\\/]src[\\/]mocks[\\/]/.test(id) } },
    },
    // import "@/lib/pose/pose.js" means src/lib/pose/pose.js, from any folder (also in vitest.config.js and jsconfig.json).
    resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
    server: {
      port: 5174,
      proxy: { "/api": env.API_PROXY_TARGET || "http://127.0.0.1:8000" },
      // The exercise registry lives outside frontend/ (exercises/ at the repo root, shared with the backend).
      fs: { allow: [searchForWorkspaceRoot(process.cwd()), fileURLToPath(new URL("../exercises", import.meta.url))] },
    },
  };
});
