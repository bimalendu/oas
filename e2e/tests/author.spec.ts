import { expect, signInAsStaff, test } from "./support/fixtures";
import { staffCredentials } from "./support/staff";

// 1×1 transparent PNG.
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

test("an author writes a question with a formula and an image, a reviewer approves it, and it is published in a paper", async ({
  page,
}, testInfo) => {
  const tag = `e2e-${staffCredentials().run}-${testInfo.project.name}`.toLowerCase();
  const stem = `Which formula is water? ${tag}`;
  await signInAsStaff(page);

  // Write the question.
  await page.getByRole("link", { name: "Questions" }).first().click();
  await page.getByRole("link", { name: "New question" }).click();
  await page.getByLabel("Tags").fill(tag);
  const body = page.getByRole("textbox", { name: "Question", exact: true });
  await body.click();
  await page.keyboard.type(stem + " ");

  const questionToolbar = page.getByRole("toolbar", { name: "Formatting for Question" });
  await questionToolbar.getByRole("button", { name: "Insert formula" }).click();
  await page.getByRole("dialog").getByLabel("LaTeX").fill("\\ce{H2O}");
  await page.getByRole("dialog").getByRole("button", { name: "Insert" }).click();
  await expect(body.locator(".katex")).toBeVisible();

  await questionToolbar.getByRole("button", { name: "Insert image" }).click();
  await page.getByRole("dialog").locator('input[type="file"]').setInputFiles({
    name: "dot.png",
    mimeType: "image/png",
    buffer: PNG,
  });
  await page.getByRole("dialog").getByLabel("Description for screen readers").fill("A dot");
  await page.getByRole("dialog").getByRole("button", { name: "Insert" }).click();
  await expect(body.getByRole("img", { name: "A dot" })).toBeVisible();

  for (const [letter, text] of [
    ["A", "CO2"],
    ["B", "H2O"],
    ["C", "NaCl"],
    ["D", "O2"],
  ] as const) {
    await page.getByRole("textbox", { name: `Option ${letter}` }).click();
    await page.keyboard.type(text);
  }
  await page.getByText("Option B is correct").click();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page).toHaveURL(/\/questions\/[0-9a-f-]{36}$/);
  await page.getByRole("button", { name: "Send for review" }).click();
  await expect(page.getByText("In review").first()).toBeVisible();

  // Review it.
  await page.getByRole("link", { name: "Review" }).first().click();
  await page.getByRole("button", { name: new RegExp(tag) }).click();
  await expect(page.locator(".katex").first()).toBeVisible();
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("1 question reviewed.")).toBeVisible();

  // Build and publish a paper with it.
  await page.getByRole("link", { name: "Papers" }).first().click();
  await page.getByLabel("New paper title").fill(`Paper ${tag}`);
  await page.getByRole("button", { name: "Create paper" }).click();
  await page.getByRole("button", { name: "Add section" }).click();
  await page.getByLabel("Marks for a correct answer").fill("4");
  await page.getByLabel("Marks taken off for a wrong answer").fill("1");
  await page.getByRole("button", { name: "Add questions" }).click();
  await page.getByRole("dialog").getByLabel("Tag").fill(tag);
  await page.getByRole("dialog").getByText(stem).click();
  await page.getByRole("dialog").getByRole("button", { name: "Add 1 question" }).click();
  await expect(page.getByText("1 question, 4 marks in total")).toBeVisible();
  await page.getByRole("button", { name: "Save paper" }).click();
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText(/^Published\./)).toBeVisible();
  await expect(page.getByText(/^Set A: encrypted bundle/)).toBeVisible();
  await expect(page.getByText(/^Set B: encrypted bundle/)).toBeVisible();
});
