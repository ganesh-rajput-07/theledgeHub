import { expect, test } from "@playwright/test";
import fs from "node:fs";

import { backend, extracted, newWorkspace, truth } from "./helpers";

let workspaceId: string;

test.beforeAll(async ({ browser }) => {
  const page = await browser.newPage();
  workspaceId = await newWorkspace(page.request, "Export QA");
  const documentId = await extracted(page.request, workspaceId, "inv_10.pdf");
  await backend(page.request, "POST", `documents/${documentId}/extraction/approve`);
  await page.close();
});

async function download(page: import("@playwright/test").Page) {
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Download" }).click()]);
  return { name: file.suggestedFilename(), text: fs.readFileSync((await file.path())!, "utf8") };
}

test("standard layout downloads as Excel, CSV and JSON", async ({ page }) => {
  const answer = truth("inv_10.pdf");
  await page.goto(`/w/${workspaceId}/export`);
  expect((await download(page)).name).toMatch(/^invoice-\d{8}\.xlsx$/);

  await page.getByLabel("Format").selectOption("csv");
  const csv = await download(page);
  expect(csv.text.split("\r\n")[0]).toContain("Vendor name,Vendor GSTIN");
  expect(csv.text).toContain(answer.invoice_number);

  await page.getByLabel("Format").selectOption("json");
  const [record] = JSON.parse((await download(page)).text);
  expect(record.invoice_number).toBe(answer.invoice_number);
  expect(record.line_items).toHaveLength(answer.items.length);
});

test("a column template sets columns, order and headings; line columns give one row per line", async ({ page }) => {
  const answer = truth("inv_10.pdf");
  await page.goto(`/w/${workspaceId}/export`);
  await page.getByRole("button", { name: "New template" }).click();
  await page.getByPlaceholder("e.g. Tally purchase register").fill("QA Tally");
  await page.getByLabel("Heading for Invoice number").fill("Voucher No");
  await page.getByRole("button", { name: "Move up" }).nth(2).click(); // Vendor name above Voucher No
  await page.getByLabel("Add a column").selectOption("item.hsn");
  await page.getByRole("button", { name: "Remove column" }).nth(3).click(); // drop Vendor GSTIN

  await page.getByLabel("Heading for Total").fill("voucher no"); // repeats a heading
  await expect(page.getByText(/Each heading can be used once/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Save template" })).toBeDisabled();
  await page.getByLabel("Heading for Total").fill("Total");

  await page.getByRole("button", { name: "Save template" }).click();
  await expect(page.getByText("Invoice date · Vendor name · Voucher No · Total · HSN/SAC")).toBeVisible();

  await page.getByLabel("Format").selectOption("csv");
  await page.getByLabel("Layout").selectOption({ label: "QA Tally" });
  const lines = (await download(page)).text.replace(/^﻿/, "").trim().split("\r\n");
  expect(lines[0]).toBe("Invoice date,Vendor name,Voucher No,Total,HSN/SAC");
  expect(lines.slice(1).map((l) => l.split(",").at(-1))).toEqual(answer.items.map((i) => i.hsn));

  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByText("No templates yet")).toBeVisible();
});
