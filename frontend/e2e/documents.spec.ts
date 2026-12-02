import { expect, test } from "@playwright/test";
import path from "node:path";

import { INVOICES, newWorkspace } from "./helpers";

let workspaceId: string;

test.beforeEach(async ({ page }) => {
  workspaceId = await newWorkspace(page.request, "Documents QA");
  await page.goto(`/w/${workspaceId}/documents`);
  await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
});

const row = (page: import("@playwright/test").Page, name: string) => page.getByRole("row").filter({ hasText: name });

test("uploaded PDFs are processed until ready", async ({ page }) => {
  await page.locator("input[type=file]").setInputFiles([path.join(INVOICES, "inv_01.pdf"), path.join(INVOICES, "inv_02.pdf")]);
  for (const name of ["inv_01.pdf", "inv_02.pdf"]) {
    await expect(row(page, name).getByText("Ready")).toBeVisible({ timeout: 90_000 });
  }
  await expect(row(page, "inv_01.pdf").getByRole("cell").nth(3)).toHaveText(/\d+/); // page count read
});

test("the same file uploaded again is accepted but reported", async ({ page }) => {
  const file = path.join(INVOICES, "inv_03.pdf");
  await page.locator("input[type=file]").setInputFiles(file);
  await expect(row(page, "inv_03.pdf")).toHaveCount(1);
  await expect(page.getByRole("status")).toHaveCount(0);

  await page.locator("input[type=file]").setInputFiles(file);
  const notice = page.getByRole("status");
  await expect(notice).toContainText("Already uploaded");
  await expect(notice).toContainText("inv_03.pdf is the same file as inv_03.pdf");
  await expect(row(page, "inv_03.pdf")).toHaveCount(2); // kept, so nothing is lost
});

test("two PDFs can be merged into a new document, originals kept", async ({ page }) => {
  await page.locator("input[type=file]").setInputFiles([path.join(INVOICES, "inv_05.pdf"), path.join(INVOICES, "inv_06.pdf")]);
  await expect(row(page, "inv_06.pdf").getByText("Ready")).toBeVisible({ timeout: 90_000 });
  await page.getByLabel("Select inv_05.pdf").check();
  await page.getByLabel("Select inv_06.pdf").check();
  await page.getByRole("button", { name: "Merge 2 selected" }).click();
  await page.getByPlaceholder("Vendor invoices - October").fill("QA merged");
  await page.getByRole("button", { name: "Merge into one PDF" }).click();
  await expect(page.getByText(/Created “QA merged.pdf”/)).toBeVisible();
  await expect(row(page, "QA merged.pdf").getByText("Merged from")).toBeVisible();
  await expect(row(page, "inv_05.pdf")).toHaveCount(1);
});

test("a document can be deleted", async ({ page }) => {
  await page.locator("input[type=file]").setInputFiles(path.join(INVOICES, "inv_07.pdf"));
  await expect(row(page, "inv_07.pdf")).toHaveCount(1);
  page.once("dialog", (dialog) => dialog.accept());
  await row(page, "inv_07.pdf").getByTitle("Delete").click();
  await expect(row(page, "inv_07.pdf")).toHaveCount(0);
  await expect(page.getByText("No documents yet")).toBeVisible();
});

test("files that aren't documents are refused", async ({ page }) => {
  await page.locator("input[type=file]").setInputFiles({ name: "notes.exe", mimeType: "application/octet-stream", buffer: Buffer.from("MZ") });
  await expect(page.getByText(/notes\.exe:/)).toBeVisible();
  await expect(row(page, "notes.exe")).toHaveCount(0);
});
