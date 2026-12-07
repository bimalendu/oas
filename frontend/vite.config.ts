import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const SW_ENTRY = "sw";

/** FNV-1a, 32-bit: enough to tell one build's file list from another's. */
function fnv1a(text: string): string {
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return hash.toString(16).padStart(8, "0");
}

/**
 * Builds sw/sw.ts as /sw.js and injects the list of built files to precache, plus a version
 * derived from that list (so every deploy installs a fresh shell cache). Fonts are cached
 * as woff2 only: every supported browser reads it, and the older formats would triple the size.
 */
function serviceWorker(): Plugin {
  return {
    name: "oas-service-worker",
    apply: "build",
    enforce: "post",
    generateBundle(_options, bundle) {
      // JS the app needs to boot: the entry and its static imports. Staff pages are
      // lazy-loaded, so candidates don't download the editor; the worker still caches
      // any /assets/ file on first use.
      const startup = new Set<string>();
      const visit = (fileName: string) => {
        const chunk = bundle[fileName];
        if (!chunk || chunk.type !== "chunk" || startup.has(fileName)) return;
        startup.add(fileName);
        chunk.imports.forEach(visit);
      };
      for (const [fileName, chunk] of Object.entries(bundle)) {
        if (chunk.type === "chunk" && chunk.isEntry && chunk.name !== SW_ENTRY) visit(fileName);
      }
      const files = Object.entries(bundle)
        .filter(([f, item]) => (item.type === "chunk" ? startup.has(f) : !f.endsWith(".html")))
        .map(([f]) => f)
        .filter((f) => !f.endsWith(".map") && !/\.(woff|ttf|eot)$/.test(f))
        .map((f) => `/${f}`)
        .sort();
      const version = fnv1a(files.join("\n"));
      const sw = bundle["sw.js"];
      if (!sw || sw.type !== "chunk") throw new Error("sw.js was not built");
      sw.code = sw.code
        .replaceAll("__OAS_PRECACHE__", JSON.stringify(files))
        .replaceAll("__OAS_VERSION__", JSON.stringify(version));
    },
  };
}

// `npm run dev` proxies API calls to the stack from `make up` (core-api :8000, exam-api :8001).
export default defineConfig({
  plugins: [react(), tailwindcss(), serviceWorker()],
  server: {
    port: 5173,
    proxy: {
      "/api/exam": "http://localhost:8001",
      "/api": "http://localhost:8000",
      "/.well-known": "http://localhost:8000",
      "/bundles": {
        target: "http://localhost:8333",
        rewrite: (p) => p.replace(/^\/bundles/, "/oas-bundles"),
      },
    },
  },
  build: {
    target: "es2022",
    sourcemap: true,
    rolldownOptions: {
      input: { index: "index.html", [SW_ENTRY]: "sw/sw.ts" },
      output: {
        entryFileNames: (chunk) => (chunk.name === SW_ENTRY ? "sw.js" : "assets/[name]-[hash].js"),
      },
    },
  },
});
