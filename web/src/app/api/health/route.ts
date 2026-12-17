import { NextResponse } from "next/server";
import { authConfigured } from "@/lib/auth";
import { isLocalWithoutLogin } from "@/lib/session";

export const dynamic = "force-dynamic";

// Railway's health check. It fails while sign-in is not configured, so a
// deploy without AUTH_SECRET and AUTH_PASSWORD never replaces a working one.
export function GET(request: Request) {
  const ok = authConfigured() || isLocalWithoutLogin(request.headers.get("host"));
  return NextResponse.json({ ok }, { status: ok ? 200 : 503 });
}
