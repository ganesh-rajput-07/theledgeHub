import { expect, test } from "@playwright/test";

import { backend, extracted, newWorkspace, truth } from "./helpers";

test("approved invoices build the vendor directory; rename and forget memory", async ({ page }) => {
  const workspaceId = await newWorkspace(page.request, "Vendors QA");
  const answer = truth("inv_09.pdf");
  const documentId = await extracted(page.request, workspaceId, "inv_09.pdf");
  await backend(page.request, "POST", `documents/${documentId}/extraction/approve`);

  await page.goto(`/w/${workspaceId}/vendors`);
  const vendor = page.getByRole("button").filter({ hasText: answer.vendor_gstin });
  await expect(vendor).toContainText(answer.vendor_name);
  await expect(page.getByText("Memory: 1 approved")).toBeVisible();

  await vendor.click();
  await expect(page.getByRole("row").filter({ hasText: answer.invoice_number })).toContainText("approved");

  page.once("dialog", (dialog) => dialog.accept("QA Renamed Supplier"));
  await page.getByRole("button", { name: "Rename" }).click();
  await expect(page.getByText("QA Renamed Supplier")).toBeVisible();

  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Forget memory" }).click();
  await expect(page.getByText("No memory yet")).toBeVisible();
});
