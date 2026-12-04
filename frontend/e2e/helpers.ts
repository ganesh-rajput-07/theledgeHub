import { expect, type APIRequestContext } from "@playwright/test";
// Each spec reads its own generated invoices: the duplicate rule (rightly) blocks approving one invoice twice in an organization.
import fs from "node:fs";
import path from "node:path";

import { AUTH_DIR, type ACCOUNTS } from "./accounts";

/** Generated Indian GST invoices with an answer key (backend/evaluation/indian_invoices.py). */
export const INVOICES = path.resolve("../backend/evaluation/indian_invoices_data");

export type Truth = {
  file: string;
  vendor_name: string;
  vendor_gstin: string;
  invoice_number: string;
  invoice_date: string;
  total: number;
  scanned: boolean;
  trap: string | null;
  items: { hsn: string; gst_rate: number; amount: number }[];
};

export const truth = (file: string): Truth =>
  (JSON.parse(fs.readFileSync(path.join(INVOICES, "truth.json"), "utf8")) as Truth[]).find((t) => t.file === file)!;

/** The accounts global setup registered for this run. */
export const accounts = (): typeof ACCOUNTS => JSON.parse(fs.readFileSync(`${AUTH_DIR}/accounts.json`, "utf8"));

/** Calls the API through the web app's proxy, as the signed-in user of `request`. */
export async function backend<T = unknown>(
  request: APIRequestContext,
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  url: string,
  data?: unknown,
): Promise<T> {
  const response = await request.fetch(`/api/backend/${url}`, { method, data });
  expect(response.ok(), `${method} ${url}: ${response.status()} ${await response.text()}`).toBeTruthy();
  return (response.status() === 204 ? null : await response.json()) as T;
}

export async function organizationId(request: APIRequestContext): Promise<string> {
  const orgs = await backend<{ id: string }[]>(request, "GET", "organizations");
  return orgs[0].id;
}

/** A fresh workspace (client) for one spec, so specs never see each other's documents. */
export async function newWorkspace(request: APIRequestContext, name: string): Promise<string> {
  const org = await organizationId(request);
  const workspace = await backend<{ id: string }>(request, "POST", `organizations/${org}/workspaces`, {
    name: `${name} ${Date.now()}`,
  });
  return workspace.id;
}

export async function upload(request: APIRequestContext, workspaceId: string, file: string): Promise<string> {
  const response = await request.post(`/api/backend/workspaces/${workspaceId}/documents`, {
    multipart: {
      file: { name: file, mimeType: "application/pdf", buffer: fs.readFileSync(path.join(INVOICES, file)) },
    },
  });
  expect(response.status(), await response.text()).toBe(202);
  return (await response.json()).document_id;
}

export async function waitUntilReady(request: APIRequestContext, documentId: string): Promise<void> {
  await expect
    .poll(async () => (await backend<{ status: string }>(request, "GET", `documents/${documentId}/status`)).status, {
      timeout: 90_000,
    })
    .toBe("completed");
}

/** Uploads and extracts through the API: the starting point for specs that test what comes after. */
export async function extracted(request: APIRequestContext, workspaceId: string, file: string): Promise<string> {
  const documentId = await upload(request, workspaceId, file);
  await waitUntilReady(request, documentId);
  await backend(request, "POST", `documents/${documentId}/extraction`, {});
  await expect
    .poll(async () => (await backend<{ status: string }>(request, "GET", `documents/${documentId}/extraction`)).status, {
      timeout: 90_000,
    })
    .toBe("needs_review");
  return documentId;
}

export const money = (n: number) => n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
