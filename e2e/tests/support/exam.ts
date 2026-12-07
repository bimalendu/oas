import type { Page } from "@playwright/test";

import { expect } from "./fixtures";

// Options are matched by text: in set B they are shuffled, and letters follow the screen.
export const option = (text: string) => new RegExp(`\\.\\s*${text.replace(/[+]/g, "\\+")}$`);

/** Click an option the way a candidate does: on its label (the input itself is visually hidden). */
export async function choose(page: Page, role: "radio" | "checkbox", text: string): Promise<void> {
  await page.locator("label", { has: page.getByRole(role, { name: option(text) }) }).click();
}

export async function openExam(page: Page, title: string): Promise<void> {
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  const card = page.locator("li", { has: page.getByRole("heading", { name: title }) });
  await card.getByRole("link", { name: /Start exam|Resume exam/ }).click();
  await page.getByRole("button", { name: /Start exam|Resume exam/ }).click();
  await expect(page.getByRole("heading", { name: /^Question 1 of 3/ })).toBeVisible();
}

/** The device holds this many answers (written to IndexedDB, synced or not). */
export async function expectStored(page: Page, count: number): Promise<void> {
  await expect(page.getByTestId("sync-status")).toHaveAttribute("data-stored", String(count));
}

/** Everything answered so far has reached the server (nothing queued on the device). */
export async function expectSynced(page: Page): Promise<void> {
  const status = page.getByTestId("sync-status");
  await expect(status).toHaveAttribute("data-pending", "0", { timeout: 60_000 });
  await expect(status).toHaveAttribute("data-state", "synced", { timeout: 60_000 });
}

/** Q1 right (+4), Q2 half right so wrong (−1), Q3 right (+2): 5 of 10. */
export async function answerQ1(page: Page) {
  await choose(page, "radio", "4");
  await expectStored(page, 1);
}
export async function answerQ2(page: Page) {
  await page.getByRole("button", { name: "Next" }).click();
  await expect(page.getByRole("heading", { name: /^Question 2 of 3/ })).toBeVisible();
  await choose(page, "checkbox", "2");
  await expectStored(page, 2);
}
export async function answerQ3(page: Page) {
  await page.getByRole("button", { name: "Next" }).click();
  await expect(page.getByRole("heading", { name: /^Question 3 of 3/ })).toBeVisible();
  await expect(page.locator(".katex").first()).toBeVisible();
  await choose(page, "radio", "H2O");
  await expectStored(page, 3);
}

export async function submitAndCheckScore(page: Page): Promise<void> {
  await page.getByRole("banner").getByRole("button", { name: "Submit" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Submit" }).click();
  await expect(page.getByTestId("submit-state")).toHaveAttribute("data-state", "done", {
    timeout: 60_000,
  });
  await page.getByRole("link", { name: "View result" }).click();
  await expect(page.getByTestId("score")).toHaveText("5.00 out of 10.00", { timeout: 60_000 });
}
