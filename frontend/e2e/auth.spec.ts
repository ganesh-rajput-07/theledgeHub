import { expect, test } from "@playwright/test";

import { accounts } from "./helpers";

// These tests start signed out.
test.use({ storageState: { cookies: [], origins: [] } });

test("signed-out visitors are sent to sign in", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
});

test("a wrong password is refused and the right one signs in", async ({ page }) => {
  const { owner } = accounts();
  await page.goto("/login");
  await page.getByLabel("Email").fill(owner.email);
  await page.getByLabel("Password").fill("not-the-password");
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.getByRole("alert").filter({ hasText: /incorrect|invalid|wrong/i })).toBeVisible();
  await expect(page).toHaveURL(/\/login/);

  await page.getByLabel("Password").fill(owner.password);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page).toHaveURL(/\/w\//);
  await expect(page.getByRole("link", { name: "Documents", exact: true })).toBeVisible();
});

test("signing out ends the session", async ({ page }) => {
  const { owner } = accounts();
  await page.goto("/login");
  await page.getByLabel("Email").fill(owner.email);
  await page.getByLabel("Password").fill(owner.password);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page).toHaveURL(/\/w\//);
  await page.getByRole("button", { name: /sign out/i }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
});

test("the register form validates input", async ({ page }) => {
  await page.goto("/register");
  await page.getByLabel("Work email").fill(accounts().owner.email); // already registered this run
  await page.getByLabel("Password").fill("short");
  await page.getByLabel("Organization").fill("QA duplicate");
  await page.getByRole("button", { name: /create account/i }).click();
  // The browser blocks a password under 8 characters before anything is sent.
  expect(await page.getByLabel("Password").evaluate((el: HTMLInputElement) => el.validity.tooShort)).toBe(true);
  await page.getByLabel("Password").fill("long-enough-password");
  await page.getByRole("button", { name: /create account/i }).click();
  await expect(page.getByRole("alert").filter({ hasText: "already exists" })).toBeVisible(); // the email is taken
});
