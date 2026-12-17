import { cookies } from "next/headers";
import { createHash, timingSafeEqual } from "crypto";
import {
  COOKIE_NAME,
  SESSION_TTL_SECONDS,
  createSessionToken,
  getAuthSecret,
  verifySessionToken,
} from "./session";

/** True when both AUTH_SECRET (32+ characters) and AUTH_PASSWORD are set. */
export function authConfigured(): boolean {
  return getAuthSecret() !== null && Boolean(process.env.AUTH_PASSWORD);
}

export function verifyPassword(input: string): boolean {
  const expected = process.env.AUTH_PASSWORD || "";
  if (!expected || getAuthSecret() === null) return false;
  // Compare fixed-length digests so the check does not leak the length.
  const a = createHash("sha256").update(input).digest();
  const b = createHash("sha256").update(expected).digest();
  return timingSafeEqual(a, b);
}

export async function setAuthCookie(): Promise<void> {
  const secret = getAuthSecret();
  if (!secret) throw new Error("AUTH_SECRET is not set or shorter than 32 characters");
  const store = await cookies();
  store.set(COOKIE_NAME, await createSessionToken(secret), {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    maxAge: SESSION_TTL_SECONDS,
    path: "/",
  });
}

export async function isAuthenticated(): Promise<boolean> {
  const secret = getAuthSecret();
  if (!secret) return false;
  const store = await cookies();
  return verifySessionToken(store.get(COOKIE_NAME)?.value, secret);
}
