import { request, type FullConfig } from "@playwright/test";
import fs from "node:fs";

import { ACCOUNTS, AUTH_DIR, type Account } from "./accounts";

/** Registers this run's owner and member (one organization each) and saves their signed-in browser state. */
export default async function globalSetup(config: FullConfig) {
  const baseURL = config.projects[0].use.baseURL!;
  fs.mkdirSync(AUTH_DIR, { recursive: true });
  for (const account of Object.values(ACCOUNTS) as Account[]) {
    const context = await request.newContext({ baseURL });
    const response = await context.post("/api/auth/register", {
      data: {
        email: account.email,
        password: account.password,
        full_name: account.name,
        organization_name: account.organization,
      },
    });
    if (!response.ok()) {
      throw new Error(
        `Could not register ${account.email}: ${response.status()} ${await response.text()}\n` +
          "Is the app running (../run.sh)? Registration allows 10 accounts per IP per 15 minutes " +
          "(REGISTER_IP_MAX_ATTEMPTS in backend/.env).",
      );
    }
    await context.storageState({ path: account.state });
    await context.dispose();
  }
  fs.writeFileSync(`${AUTH_DIR}/accounts.json`, JSON.stringify(ACCOUNTS, null, 2));
}
