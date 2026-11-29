import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// /api goes to the Python demo backend (python -m data_pipeline.demo.server).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8490" },
  },
});
