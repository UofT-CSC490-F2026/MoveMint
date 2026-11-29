import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv, searchForWorkspaceRoot } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// /api goes to the FastAPI backend (uvicorn backend.app.main:app --port 8000) when VITE_USE_MOCKS=false.
// Set API_PROXY_TARGET in .env.local to use another server, e.g. http://127.0.0.1:8490 for data_pipeline/demo/server.py.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  return {
    plugins: [react(), tailwindcss()],
    server: {
      port: 5174,
      proxy: { "/api": env.API_PROXY_TARGET || "http://127.0.0.1:8000" },
      // The exercise registry lives outside frontend/ (exercises/ at the repo root, shared with the backend).
      fs: { allow: [searchForWorkspaceRoot(process.cwd()), fileURLToPath(new URL("../exercises", import.meta.url))] },
    },
  };
});
