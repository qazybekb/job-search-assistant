import { NextRequest, NextResponse } from "next/server";
import { COOKIE_NAME, getAuthSecret, isLocalWithoutLogin, verifySessionToken } from "@/lib/session";

export async function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;

  if (pathname === "/api/health") {
    return NextResponse.next();
  }

  if (isLocalWithoutLogin(request.headers.get("host"))) {
    return pathname === "/login"
      ? NextResponse.redirect(new URL("/", request.url))
      : NextResponse.next();
  }

  // Fail closed: without a signing secret nobody can sign in.
  const secret = getAuthSecret();
  if (!secret) {
    return new NextResponse(
      "Sign-in is not configured. Set AUTH_SECRET (32 or more characters) and AUTH_PASSWORD.",
      { status: 503 }
    );
  }

  if (pathname === "/login") {
    return NextResponse.next();
  }

  const token = request.cookies.get(COOKIE_NAME)?.value;
  if (!(await verifySessionToken(token, secret))) {
    return NextResponse.redirect(new URL("/login", request.url));
  }

  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
