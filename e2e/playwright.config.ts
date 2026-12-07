import { defineConfig, devices } from "@playwright/test";

// Runs against the compose stack (`make up`), served by NGINX on :8080.
export default defineConfig({
  testDir: "./tests",
  globalSetup: "./global-setup.ts",
  timeout: 120_000,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8080",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "desktop-chromium", use: { ...devices["Desktop Chrome"] }, testIgnore: /resilience/ },
    { name: "mobile-chromium", use: { ...devices["Pixel 7"] }, testIgnore: /resilience/ },
    // Stops and starts services, so it runs on its own once the others are done.
    {
      name: "resilience",
      use: { ...devices["Desktop Chrome"] },
      testMatch: /resilience\.spec\.ts/,
      dependencies: ["desktop-chromium", "mobile-chromium"],
    },
  ],
});
