import { NextResponse } from "next/server";

import { BACKEND_URL, forwardedFor, isCrossSite } from "@/lib/server/session";

/** Set up this computer (owner or admin, online once). Nobody is signed in yet, so it doesn't need a session. */
export async function POST(request: Request) {
  if (isCrossSite(request)) return NextResponse.json({ detail: "Cross-site request" }, { status: 403 });
  const body = await request.json();
  const upstream = await fetch(`${BACKEND_URL}/api/v1/licence/activate`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...forwardedFor(request) },
    body: JSON.stringify({ email: body.email, password: body.password, renewal_key: body.renewal_key || null }),
    cache: "no-store",
  });
  return NextResponse.json(await upstream.json(), { status: upstream.status });
}
