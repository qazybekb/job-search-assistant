// Signed session tokens, shared by the middleware (Edge runtime) and server
// code (Node runtime). Uses only Web Crypto so it runs in both.
//
// Token: "v1.<expires, unix seconds>.<random nonce>.<HMAC-SHA256 of the rest>"

export const COOKIE_NAME = "auto_apply_session";
export const SESSION_TTL_SECONDS = 60 * 60 * 24 * 7; // 7 days
const MIN_SECRET_LENGTH = 32;

/** The signing secret, or null when AUTH_SECRET is missing or too short. */
export function getAuthSecret(): string | null {
  const secret = process.env.AUTH_SECRET ?? "";
  return secret.length >= MIN_SECRET_LENGTH ? secret : null;
}

/**
 * True when the dashboard runs on this computer only and needs no sign-in:
 * LOCAL_NO_LOGIN=1 is set and the browser asked for a localhost address.
 * Any other address still needs the password, so setting the variable on a
 * server by mistake does not open it. Checking the address also stops other
 * websites from reaching the dashboard under their own name.
 */
export function isLocalWithoutLogin(host: string | null): boolean {
  if (process.env.LOCAL_NO_LOGIN !== "1") return false;
  const name = (host ?? "").toLowerCase().replace(/:\d+$/, "");
  return name === "localhost" || name === "127.0.0.1" || name === "[::1]";
}

function toHex(bytes: Uint8Array): string {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

async function hmacHex(secret: string, message: string): Promise<string> {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(message));
  return toHex(new Uint8Array(sig));
}

function constantTimeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function nowSeconds(): number {
  return Math.floor(Date.now() / 1000);
}

export async function createSessionToken(secret: string, now = nowSeconds()): Promise<string> {
  const nonce = new Uint8Array(16);
  crypto.getRandomValues(nonce);
  const payload = `v1.${now + SESSION_TTL_SECONDS}.${toHex(nonce)}`;
  return `${payload}.${await hmacHex(secret, payload)}`;
}

export async function verifySessionToken(
  token: string | undefined,
  secret: string,
  now = nowSeconds()
): Promise<boolean> {
  if (!token) return false;
  const parts = token.split(".");
  if (parts.length !== 4) return false;
  const [version, expires, nonce, signature] = parts;
  if (version !== "v1" || !/^\d{1,12}$/.test(expires) || !/^[0-9a-f]{32}$/.test(nonce)) {
    return false;
  }
  if (Number(expires) <= now) return false;
  const expected = await hmacHex(secret, `${version}.${expires}.${nonce}`);
  return constantTimeEqual(signature, expected);
}
