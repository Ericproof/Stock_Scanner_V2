/**
 * Vite build and dev-server configuration for the React + Tailwind CSS frontend.
 * Proxies `/api` requests to the local FastAPI backend on port 8501 during development.
 */

import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    proxy: { "/api": "http://127.0.0.1:8501" },
  },
});
