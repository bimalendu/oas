import { execFileSync } from "node:child_process";

import { seedExam } from "./support/api";
import {
  answerQ1,
  answerQ2,
  answerQ3,
  expectSynced,
  openExam,
  submitAndCheckScore,
} from "./support/exam";
import { expect, signIn, test } from "./support/fixtures";

// Runs alone, after the other projects (see playwright.config.ts): it stops exam-api.
test("answers keep being saved while exam-api is down, and sync when it is back", async ({
  page,
  api,
}) => {
  const compose = process.env.E2E_COMPOSE_FILE;
  test.skip(!compose, "Set E2E_COMPOSE_FILE to let the test stop and start exam-api");
  const dc = (...args: string[]) =>
    execFileSync("docker", ["compose", "-f", compose ?? "", ...args], { stdio: "pipe" });

  const { title, candidate } = await seedExam(api, "kill");
  await signIn(page, candidate.roll, candidate.password);
  await openExam(page, title);
  await answerQ1(page);
  await expectSynced(page);

  dc("kill", "exam-api");
  try {
    await answerQ2(page);
    await answerQ3(page);
    await expect(page.getByTestId("sync-status")).toHaveAttribute("data-state", "offline", {
      timeout: 30_000,
    });
    await expect(page.getByTestId("sync-status")).toHaveAttribute("data-pending", "2");
  } finally {
    dc("start", "exam-api");
  }
  await expectSynced(page);
  await submitAndCheckScore(page);
});
