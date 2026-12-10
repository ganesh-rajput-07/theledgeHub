import { NextResponse } from "next/server";

import { BACKEND_URL } from "@/lib/server/session";

/** Licence status without signing in: the set-up and licence screens need it before anyone can sign in. */
export async function GET() {
  const upstream = await fetch(`${BACKEND_URL}/api/v1/licence/status`, { cache: "no-store" });
  return NextResponse.json(await upstream.json(), { status: upstream.status });
}
