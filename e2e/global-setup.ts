import { mkdir, writeFile } from "node:fs/promises";

import { request, type FullConfig } from "@playwright/test";

import { STAFF_FILE, type StaffCredentials } from "./tests/support/staff";

/**
 * Signs in as the demo admin once, and creates a staff user for this run (admin, author and
 * reviewer). Tests sign in as that user, so they stay well inside the per-account login limit.
 */
export default async function globalSetup(config: FullConfig): Promise<void> {
  const baseURL = config.projects[0]?.use.baseURL ?? "http://localhost:8080";
  const tenant = process.env.E2E_TENANT ?? "demo";
  const ctx = await request.newContext({ baseURL });
  const login = await ctx.post("/api/identity/v1/auth/login", {
    data: {
      tenant,
      login: process.env.E2E_ADMIN_EMAIL ?? "admin@demo.test",
      password: process.env.E2E_ADMIN_PASSWORD ?? "demo-admin-password",
    },
  });
  if (!login.ok())
    throw new Error(`Admin login failed: ${String(login.status())} ${await login.text()}`);
  const { access_token: token } = (await login.json()) as { access_token: string };

  const run = Date.now().toString(36);
  const staff: StaffCredentials = {
    tenant,
    email: `e2e-staff-${run}@demo.test`,
    password: `e2e-staff-password-${run}`,
    run,
  };
  const created = await ctx.post("/api/identity/v1/users", {
    headers: { Authorization: `Bearer ${token}` },
    data: {
      email: staff.email,
      full_name: "E2E Staff",
      password: staff.password,
      roles: ["admin", "author", "reviewer"],
    },
  });
  if (!created.ok()) throw new Error(`Creating staff failed: ${await created.text()}`);
  await ctx.dispose();

  await mkdir(".auth", { recursive: true });
  await writeFile(STAFF_FILE, JSON.stringify(staff));
}
