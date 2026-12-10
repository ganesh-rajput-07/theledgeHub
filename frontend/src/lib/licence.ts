// Installed (desktop) build on the firm's main computer: a stored licence, checked offline. Set at build time.
export const DESKTOP = process.env.NEXT_PUBLIC_LICENCE_MODE === "desktop";
export const SITE_URL = process.env.NEXT_PUBLIC_LICENCE_SITE_URL ?? "";

/** Rules: docs/licensing-guide.md. can_work = everything; can_export = view and export only. */
export type LicenceCode =
  | "setup"
  | "active"
  | "grace"
  | "refused"
  | "expired"
  | "offline"
  | "clock_wrong"
  | "locked";

export type LicenceStatus = {
  mode: "off" | "desktop";
  code: LicenceCode;
  message?: string;
  can_work: boolean;
  can_export: boolean;
  firm?: string | null;
  plan?: string | null;
  ends_on?: string | null;
  days_left?: number | null;
  trial?: boolean;
  access_until?: string | null;
  export_until?: string | null;
  offline_until?: string | null;
  warnings?: string[];
  last_checkin_at?: string | null;
  last_error?: string | null;
  app_version?: string;
};

export async function licenceStatus(): Promise<LicenceStatus> {
  const response = await fetch("/api/licence/status", { cache: "no-store" });
  return response.json();
}
