# End-to-end QA (Playwright)

Real-browser tests of every screen against the running app: sign-in, documents, review, vendors, export, rules,
settings and research. 18 tests, about 3 minutes.

## Run

1. Start the app: from the repo root, `./run.sh` (API on :8001, web on :3000). Each run registers two accounts,
   and registration allows 10 per IP per 15 minutes, so for repeated local runs start the API with
   `REGISTER_IP_MAX_ATTEMPTS=500 LOGIN_IP_MAX_ATTEMPTS=500`.
2. From `frontend/`: `npm run e2e` (headless) or `npm run e2e:ui` (Playwright's UI). `npm run e2e:report` opens the
   last HTML report; failures keep a screenshot and a trace.

The installed Google Chrome is used. For Playwright's own Chromium: `npx playwright install chromium` and
`PW_CHANNEL=chromium npm run e2e`. `E2E_BASE_URL` points the tests at another deployment.

## How the tests are organised

- `global-setup.ts` registers a fresh owner and member per run (`accounts.ts`); their sign-in state is in `.auth/`
  (gitignored).
- Each spec creates its own workspace and reads its own generated invoices from
  `backend/evaluation/indian_invoices_data` (answer key in `truth.json`), because the duplicate rule rightly blocks
  approving the same invoice twice in one organization.
- The research spec uses the offline `mock` AI provider, which the API allows outside production.
