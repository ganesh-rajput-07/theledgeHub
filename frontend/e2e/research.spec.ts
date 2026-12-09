import { expect, test } from "@playwright/test";

import { backend, newWorkspace, organizationId, waitUntilReady } from "./helpers";

test("questions are answered from the documents, with a citation", async ({ page }) => {
  const org = await organizationId(page.request);
  // The offline mock model (development only) quotes the best-matching source with a citation.
  await backend(page.request, "POST", `organizations/${org}/providers`, {
    provider: "mock",
    label: `QA mock ${Date.now()}`,
    default_model: "mock-1",
  });
  const workspaceId = await newWorkspace(page.request, "Research QA");
  const response = await page.request.post(`/api/backend/workspaces/${workspaceId}/documents`, {
    multipart: {
      file: {
        name: "warranty.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("Warranty policy\n\nEvery loom sold by us carries a warranty of 18 months from delivery."),
      },
    },
  });
  await waitUntilReady(page.request, (await response.json()).document_id);

  await page.goto(`/w/${workspaceId}/research`);
  await page.getByRole("button", { name: "Start conversation" }).click();
  await page.getByPlaceholder(/Ask a question about your documents/).fill("How long is the warranty on a loom?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText(/According to the documents: .*18 months/)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("warranty.txt").first()).toBeVisible(); // the cited source
});
