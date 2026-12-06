import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// `npm run dev` proxies API calls to a core-api on :8000 (for example from `make up`).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/.well-known": "http://localhost:8000",
    },
  },
  build: {
    target: "es2022",
    sourcemap: true,
  },
});
