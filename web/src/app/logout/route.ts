import { NextResponse } from "next/server";
import { COOKIE_NAME } from "@/lib/session";

// Logout changes state, so it is POST only. A relative Location keeps the
// redirect on the public host behind a proxy.
export async function POST() {
  const response = new NextResponse(null, { status: 303, headers: { Location: "/login" } });
  response.cookies.delete(COOKIE_NAME);
  return response;
}
