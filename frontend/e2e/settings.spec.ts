import { expect, test } from "@playwright/test";

import { ACCOUNTS } from "./accounts";
import { accounts, newWorkspace, organizationId } from "./helpers";

test("owners add workspaces and members; members can't edit export templates", async ({ page, browser }) => {
  const { member } = accounts();
  const org = await organizationId(page.request);
  await page.goto(`/org/${org}/settings`);

  const name = `QA Client ${Date.now()}`;
  await page.getByLabel("New workspace").fill(name);
  await page.getByRole("button", { name: "Create" }).click();
  await expect(page.getByRole("link", { name, exact: true }).first()).toBeVisible();

  await page.getByLabel("Add member by email").fill(member.email);
  await page.getByRole("button", { name: "Add" }).click();
  await expect(page.getByText(member.email)).toBeVisible();
  await page.reload(); // the activity log is read when the page opens
  await expect(page.getByText("added a member").first()).toBeVisible();
  await expect(page.getByText("created workspace").first()).toBeVisible();

  const workspaceId = await newWorkspace(page.request, "Shared QA");
  const memberContext = await browser.newContext({ storageState: ACCOUNTS.member.state });
  const memberPage = await memberContext.newPage();
  await memberPage.goto(`/w/${workspaceId}/export`);
  await expect(memberPage.getByText("Owners and admins can create and change them.")).toBeVisible();
  await expect(memberPage.getByRole("button", { name: "New template" })).toHaveCount(0);
  await memberContext.close();
});
