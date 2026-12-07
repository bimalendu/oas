import { test as base, expect, type Page } from "@playwright/test";

import { Api } from "./api";
import { staffCredentials } from "./staff";

export const test = base.extend<object, { api: Api }>({
  api: [
    async ({ playwright }, use, workerInfo) => {
      const ctx = await playwright.request.newContext({
        baseURL: workerInfo.project.use.baseURL ?? "http://localhost:8080",
      });
      await use(new Api(ctx));
      await ctx.dispose();
    },
    { scope: "worker" },
  ],
});

export { expect };

export async function signIn(page: Page, login: string, password: string): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Organisation code").fill(staffCredentials().tenant);
  await page.getByLabel("Email or roll number").fill(login);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: /^Welcome, / })).toBeVisible();
}

export async function signInAsStaff(page: Page): Promise<void> {
  const staff = staffCredentials();
  await signIn(page, staff.email, staff.password);
}
