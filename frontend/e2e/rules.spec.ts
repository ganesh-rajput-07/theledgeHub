import { expect, test } from "@playwright/test";

import { extracted, newWorkspace } from "./helpers";

test("a custom rule flags invoices waiting for review", async ({ page }) => {
  const workspaceId = await newWorkspace(page.request, "Rules QA");
  await extracted(page.request, workspaceId, "inv_11.pdf");

  await page.goto(`/w/${workspaceId}/rules`);
  await expect(page.getByText("Quantity x rate = amount")).toBeVisible(); // the built-in line check
  await page.getByRole("button", { name: "Add rule" }).click();
  const rule = page.getByRole("listitem").filter({ has: page.getByLabel("Rule enabled") });
  await rule.getByLabel("Field").selectOption("total");
  await rule.getByLabel("Condition").selectOption("greater_than");
  await rule.getByLabel("Value").fill("1");
  await rule.getByLabel("Message shown to the reviewer").fill("QA: needs partner sign-off");
  await page.getByRole("button", { name: "Save rules" }).click();
  await expect(page.getByRole("button", { name: "Save rules" })).toBeDisabled();

  await page.goto(`/w/${workspaceId}/review`);
  await page.getByRole("button").filter({ hasText: "inv_11.pdf" }).click();
  await expect(page.getByText("QA: needs partner sign-off")).toBeVisible();
});
