import { seedExam } from "./support/api";
import {
  answerQ1,
  answerQ2,
  answerQ3,
  expectSynced,
  openExam,
  option,
  submitAndCheckScore,
} from "./support/exam";
import { expect, signIn, test } from "./support/fixtures";

test("a candidate signs in with a roll number, sits the exam and sees the score", async ({
  page,
  api,
}) => {
  const { title, candidate } = await seedExam(api, "sit");
  await signIn(page, candidate.roll, candidate.password);
  await openExam(page, title);
  await answerQ1(page);
  await answerQ2(page);
  await answerQ3(page);
  await expectSynced(page);
  await expect(page.getByText("3 of 3 answered")).toBeVisible();
  await submitAndCheckScore(page);
});

test("answers given offline survive a reload and reach the server when the connection returns", async ({
  page,
  context,
  api,
}) => {
  const { title, candidate } = await seedExam(api, "off");
  await signIn(page, candidate.roll, candidate.password);
  await openExam(page, title);
  // The service worker must be in control (and its precache done) before going offline.
  await page.waitForFunction(async () => {
    await navigator.serviceWorker.ready;
    return navigator.serviceWorker.controller !== null;
  });
  await answerQ1(page);
  await expectSynced(page);

  await context.setOffline(true);
  await answerQ2(page);
  await expect(page.getByTestId("sync-status")).toHaveAttribute("data-state", "offline");
  // Q2 is on the device and is the only thing waiting to be sent.
  await expect(page.getByTestId("sync-status")).toHaveAttribute("data-pending", "1");

  // Reload with no network: the exam comes back from this device, answers included.
  await page.reload();
  await expect(page.getByRole("heading", { name: /^Question 2 of 3/ })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: option("2") })).toBeChecked();
  await expect(page.getByTestId("sync-status")).toHaveAttribute("data-state", "offline");
  await answerQ3(page);

  await context.setOffline(false);
  await expectSynced(page);
  await submitAndCheckScore(page);
});
