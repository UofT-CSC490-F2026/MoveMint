import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// /api goes to the Python demo backend (python -m a2.demo.server) when VITE_USE_MOCKS=false.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5174,
    proxy: { "/api": "http://127.0.0.1:8490" },
  },
});
