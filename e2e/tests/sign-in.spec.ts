import { expect, test } from "@playwright/test";

const tenant = process.env.E2E_TENANT ?? "demo";
const email = process.env.E2E_ADMIN_EMAIL ?? "admin@demo.test";
const password = process.env.E2E_ADMIN_PASSWORD ?? "demo-admin-password";

test("unauthenticated visitors are sent to sign in", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("wrong password shows an error without signing in", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Organisation code").fill(tenant);
  await page.getByLabel("Email or roll number").fill(email);
  await page.getByLabel("Password").fill("definitely-wrong");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText("wrong");
  await expect(page).toHaveURL(/\/login$/);
});

test("admin signs in, survives a reload, switches to Odia and signs out", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Organisation code").fill(tenant);
  await page.getByLabel("Email or roll number").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page.getByRole("heading", { name: /^Welcome, / })).toBeVisible();
  await expect(page.getByText("Administrator")).toBeVisible();

  // The access token is memory-only; a reload restores the session from the refresh cookie.
  await page.reload();
  await expect(page.getByRole("heading", { name: /^Welcome, / })).toBeVisible();

  await page.getByRole("radio", { name: "ଓଡ଼ିଆ" }).click();
  await expect(page.getByRole("heading", { name: /^ସ୍ୱାଗତ, / })).toBeVisible();
  await expect(page.getByText("ପ୍ରଶାସକ")).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "or");

  await page.getByRole("button", { name: "ସାଇନ୍ ଆଉଟ୍ କରନ୍ତୁ" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.reload();
  await expect(page).toHaveURL(/\/login$/);
});
