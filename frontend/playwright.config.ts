import { defineConfig } from "@playwright/test";

/**
 * Automated QA in a real browser against a running app (web on :3000, API on :8001; start both with ../run.sh).
 *   npm run e2e            headless, all specs
 *   npm run e2e:ui         Playwright's UI mode
 * E2E_BASE_URL points at another deployment. PW_CHANNEL picks the browser: "chrome" (the installed Google Chrome,
 * the default) or "chromium" (after `npx playwright install chromium`, as in CI).
 */
export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  // Specs share one test organization (registration is rate limited per IP), each in its own workspace.
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 120_000, // reading a scanned invoice can take a while
  expect: { timeout: 30_000 },
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  outputDir: "test-results",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    channel: process.env.PW_CHANNEL === "chromium" ? undefined : (process.env.PW_CHANNEL ?? "chrome"),
    storageState: "e2e/.auth/owner.json",
    viewport: { width: 1440, height: 960 },
    acceptDownloads: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
});
