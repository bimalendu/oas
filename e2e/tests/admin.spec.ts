import { expect, signInAsStaff, test } from "./support/fixtures";
import { staffCredentials } from "./support/staff";

test("an admin imports candidates from CSV, prints credentials, schedules an exam and enrols them", async ({
  page,
  api,
}, testInfo) => {
  const run =
    `${staffCredentials().run}${testInfo.project.name === "desktop-chromium" ? "D" : "M"}`.toUpperCase();
  const paperTitle = `Paper ADM-${run}`;
  const q = await api.approvedQuestion({
    text: `Admin flow ${run}`,
    options: ["yes", "no"],
    correct: [0],
  });
  await api.publishedPaper(
    paperTitle,
    [{ title: "Only", correct: "1", wrong: "0", questions: [q] }],
    1,
  );

  await signInAsStaff(page);
  await page.getByRole("link", { name: "Users" }).first().click();
  await page
    .getByLabel("Or paste the CSV")
    .fill(`roll_number,full_name,email\nA${run}-1,Asha Das,\nA${run}-2,"Behera, Bimal",\n`);
  await expect(page.getByText("2 candidates ready to import.")).toBeVisible();
  await page.getByRole("button", { name: "Import 2 candidates" }).click();
  await expect(page.getByRole("heading", { name: "Credentials for 2 candidates" })).toBeVisible();
  await expect(page.getByTestId("password")).toHaveCount(2);
  await expect(page.getByText("Behera, Bimal")).toBeVisible();
  await page.getByRole("button", { name: "Done" }).click();

  await page.getByRole("link", { name: "Exams" }).first().click();
  await page.getByRole("button", { name: "New exam" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Exam title").fill(`Exam ADM-${run}`);
  await dialog
    .getByLabel("Published paper")
    .selectOption({ label: `${paperTitle} (1 questions, 1.00 marks)` });
  await dialog.getByLabel("Duration (minutes)").fill("45");
  await dialog.getByRole("button", { name: "Create exam" }).click();
  await expect(page.getByRole("heading", { name: `Exam ADM-${run}` })).toBeVisible();

  await page.getByLabel("Or enrol by roll number").fill(`A${run}-1\nA${run}-2`);
  await page.getByRole("button", { name: "Enrol these" }).click();
  await expect(page.getByText("Enrolled 2 (already enrolled: 0).")).toBeVisible();
  await expect(page.getByRole("row", { name: /Asha Das/ })).toContainText("Not started");
  await expect(page.getByRole("row", { name: /Behera, Bimal/ })).toBeVisible();
});
