/// <reference lib="webworker" />
/**
 * OAS service worker, hand-written (Cache Storage API, no libraries).
 *
 * - The app shell (HTML, JS, CSS, fonts) is precached at install, so the exam page opens
 *   with no network at all. The list is injected at build time (vite.config.ts).
 * - Encrypted paper bundles are content-addressed and immutable: cache-first, forever.
 * - API calls always go to the network; answers are queued by the app in IndexedDB.
 *
 * A new version waits until every tab is closed before taking over, so a deploy never
 * swaps code under a candidate mid-exam.
 */
declare const __OAS_PRECACHE__: string[];
declare const __OAS_VERSION__: string;

const sw = self as unknown as ServiceWorkerGlobalScope;

const SHELL_CACHE = `oas-shell-${__OAS_VERSION__}`;
const BUNDLE_CACHE = "oas-bundles-v1"; // shared with the app (candidate/crypto.ts)
const NAVIGATION_TIMEOUT_MS = 4000;

sw.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(["/index.html", ...__OAS_PRECACHE__])),
  );
});

sw.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      for (const name of await caches.keys()) {
        if (name.startsWith("oas-shell-") && name !== SHELL_CACHE) await caches.delete(name);
      }
      await sw.clients.claim();
    })(),
  );
});

async function fromCacheOrNetwork(request: Request, cacheName: string): Promise<Response> {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);
  if (cached) return cached;
  const response = await fetch(request);
  if (response.ok) await cache.put(request, response.clone());
  return response;
}

/** Fresh HTML when the network answers in time; the cached shell when it doesn't. */
async function navigation(request: Request): Promise<Response> {
  const shell = () => caches.match("/index.html", { cacheName: SHELL_CACHE });
  try {
    const response = await Promise.race([
      fetch(request),
      new Promise<never>((_, reject) => {
        setTimeout(() => {
          reject(new Error("timeout"));
        }, NAVIGATION_TIMEOUT_MS);
      }),
    ]);
    if (response.ok) return response;
    return (await shell()) ?? response;
  } catch (error) {
    const cached = await shell();
    if (cached) return cached;
    throw error;
  }
}

sw.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== sw.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/.well-known/")) return;

  if (url.pathname.startsWith("/bundles/")) {
    event.respondWith(fromCacheOrNetwork(request, BUNDLE_CACHE));
  } else if (request.mode === "navigate") {
    event.respondWith(navigation(request));
  } else if (url.pathname.startsWith("/assets/")) {
    event.respondWith(fromCacheOrNetwork(request, SHELL_CACHE));
  }
});
