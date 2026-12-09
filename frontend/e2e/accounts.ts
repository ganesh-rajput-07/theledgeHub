/** The two accounts of a test run: unique emails per run, so runs never collide. */
export type Account = { email: string; password: string; name: string; organization: string; state: string };

export const AUTH_DIR = "e2e/.auth";
const run = process.env.E2E_RUN_ID ?? String(Date.now());

export const ACCOUNTS = {
  owner: {
    email: `qa-owner-${run}@example.com`,
    password: "qa-password-123",
    name: "QA Owner",
    organization: `QA Org ${run}`,
    state: `${AUTH_DIR}/owner.json`,
  },
  member: {
    email: `qa-member-${run}@example.com`,
    password: "qa-password-123",
    name: "QA Member",
    organization: `QA Member Org ${run}`,
    state: `${AUTH_DIR}/member.json`,
  },
} satisfies Record<string, Account>;
