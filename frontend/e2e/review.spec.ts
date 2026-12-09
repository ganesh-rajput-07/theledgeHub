import { expect, test, type Page } from "@playwright/test";

import { backend, extracted, newWorkspace, truth, upload, waitUntilReady } from "./helpers";

const field = (page: Page, label: string) => page.getByRole("textbox", { name: new RegExp(`^${label}`) });
const listItem = (page: Page, file: string) => page.getByRole("button").filter({ hasText: file });

test("extract, check the fields against the answer key, correct one, and approve", async ({ page }) => {
  const workspaceId = await newWorkspace(page.request, "Review QA");
  const answer = truth("inv_01.pdf");
  const documentId = await upload(page.request, workspaceId, "inv_01.pdf");
  await waitUntilReady(page.request, documentId);

  await page.goto(`/w/${workspaceId}/review`);
  await page.getByRole("button", { name: "Extract 1 new" }).click();
  await expect(listItem(page, "inv_01.pdf").getByText("Needs review")).toBeVisible({ timeout: 90_000 });
  await listItem(page, "inv_01.pdf").click();

  await expect(field(page, "Vendor name")).toHaveValue(answer.vendor_name);
  await expect(field(page, "Vendor GSTIN")).toHaveValue(answer.vendor_gstin);
  await expect(field(page, "Invoice number")).toHaveValue(answer.invoice_number);
  await expect(field(page, "Invoice date")).toHaveValue(answer.invoice_date);
  // Line items: one row per item on the invoice, plus header and footer rows.
  await expect(page.getByRole("row").filter({ hasText: answer.items[0].hsn })).toHaveCount(1);

  await field(page, "Invoice number").fill("QA-EDITED-1");
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeDisabled(); // save first
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(field(page, "Invoice number")).toHaveValue("QA-EDITED-1");

  // Wait for the saved version: the form is rebuilt from it, which would close a panel opened too early.
  await expect(page.getByText("Corrected by a reviewer")).toBeVisible();
  await page.getByText(/^History \(2\)/).click();
  await expect(page.getByText("Corrected").first()).toBeVisible();
  await expect(page.getByText("QA-EDITED-1").last()).toBeVisible();

  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByRole("button", { name: "Approved", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: /^Approved 1$/ }).click(); // the filter
  await expect(listItem(page, "inv_01.pdf")).toBeVisible();
});

test("a wrong GST rate is an error that blocks approval", async ({ page }) => {
  const workspaceId = await newWorkspace(page.request, "Trap QA");
  await extracted(page.request, workspaceId, "inv_04.pdf"); // a scanned invoice charging the wrong GST rate
  await page.goto(`/w/${workspaceId}/review`);
  await listItem(page, "inv_04.pdf").click();
  await expect(page.getByText(/Tax charged is .* but the items' GST rates/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toBeDisabled();
});

test("reject needs a reason, and the filters sort invoices", async ({ page }) => {
  const workspaceId = await newWorkspace(page.request, "Reject QA");
  await extracted(page.request, workspaceId, "inv_02.pdf");
  await extracted(page.request, workspaceId, "inv_03.pdf");
  await page.goto(`/w/${workspaceId}/review`);
  await listItem(page, "inv_02.pdf").click();
  page.once("dialog", (dialog) => dialog.accept("Not this client's invoice"));
  await page.getByRole("button", { name: "Reject", exact: true }).click();
  await expect(page.getByRole("button", { name: "Rejected", exact: true })).toBeDisabled();

  await expect(page.getByRole("button", { name: /^All 2$/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Rejected 1$/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Needs review 1$/ })).toBeVisible();
  await page.getByRole("button", { name: /^Exceptions \d$/ }).click();
  await expect(listItem(page, "inv_02.pdf")).toBeVisible();

  const history = await backend<{ events: { action: string; note: string | null }[] }>(
    page.request,
    "GET",
    `documents/${(await backend<{ document_id: string; filename: string }[]>(page.request, "GET", `workspaces/${workspaceId}/extractions`)).find((e) => e.filename === "inv_02.pdf")!.document_id}/extraction/history`,
  );
  expect(history.events.find((e) => e.action === "rejected")?.note).toBe("Not this client's invoice");
});
