"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { DESKTOP, licenceStatus } from "@/lib/licence";

/** Installed app: a red banner in grace or view-only modes, an amber one for warnings (offline soon, ending soon). */
export function LicenceBanner() {
  const { data } = useQuery({
    queryKey: ["licence"],
    queryFn: licenceStatus,
    enabled: DESKTOP,
    refetchInterval: 60_000,
  });
  if (!DESKTOP || !data || data.mode !== "desktop") return null;
  const serious = data.code !== "active";
  const text = serious ? data.message : data.warnings?.join(" ");
  if (!text) return null;

  return (
    <div
      role="status"
      className={
        serious
          ? "flex items-center justify-between gap-4 border-b border-red-200 bg-red-50 px-6 py-2.5 text-sm text-red-800"
          : "flex items-center justify-between gap-4 border-b border-amber-200 bg-amber-50 px-6 py-2.5 text-sm text-amber-800"
      }
    >
      <span>
        {!data.can_work && <b>View and export only. </b>}
        {text}
      </span>
      <Link
        href="/licence"
        className="shrink-0 rounded-md bg-white px-3 py-1.5 font-medium ring-1 ring-current hover:bg-slate-50"
      >
        {serious ? "Renew or check" : "Details"}
      </Link>
    </div>
  );
}
