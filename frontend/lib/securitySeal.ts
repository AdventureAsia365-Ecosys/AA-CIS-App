// frontend/lib/securitySeal.ts
// AA-1366 (root ADR 0006d) — server-only keys and seals of the staff sign-in cookies and the BFF-to-API proof:
//   - deriveKey: HKDF-SHA256 from a server secret the BFF already holds, one key per label (domain separation). The raw
//     secret itself never keys a cookie, so a key that leaks says nothing about the secret or the other keys;
//   - seal / unseal: AES-256-GCM with the cookie name as associated data. The browser keeps the cookie but cannot read
//     it (the step-up tokens, the PKCE verifier and nonce) nor change it (any change fails the tag);
//   - mark: HMAC-SHA256, for values that only need integrity (the Security page's step marks);
//   - bffProof: what the BFF proves to the CIS API on POST /auth/staff-security (api/core/staff_security.py
//     verify_bff_proof computes the same value): HMAC over a timestamp and the SHA-256 of the exact body;
//   - signedInRecently / signedInSince: the freshness rules of a step-up sign-in (auth_time).
// No Next.js import: testable with node --test.
import { createCipheriv, createDecipheriv, createHash, createHmac, hkdfSync, randomBytes, timingSafeEqual } from "node:crypto";

/** HKDF salt shared with api/core/staff_security.py (the proof key); a fixed, public context string. */
export const KEY_SALT = "aa-cis-staff-web/v1";

/** Key labels. A new use takes a new label; never reuse one for two purposes. */
export const KEY_LABELS = {
  oauthTx: "oauth-transaction-cookie",
  securityCookie: "security-step-up-cookie",
  securityMark: "security-step-mark",
  bffProof: "staff-security-bff-proof",
} as const;

/** A 32-byte key for `label`, or null when the server secret is not configured (never a key from an empty secret). */
export function deriveKey(secret: string | undefined | null, label: string): Buffer | null {
  if (!secret) return null;
  return Buffer.from(hkdfSync("sha256", secret, KEY_SALT, label, 32));
}

function b64url(buf: Buffer): string {
  return buf.toString("base64url");
}

const SEAL_PREFIX = "v1.";
const IV_BYTES = 12;
const TAG_BYTES = 16;

/** "v1.<base64url(iv | ciphertext | tag)>": AES-256-GCM, a fresh random IV per value, `aad` bound (the cookie name). */
export function seal(key: Buffer, plaintext: string, aad: string): string {
  const iv = randomBytes(IV_BYTES);
  const cipher = createCipheriv("aes-256-gcm", key, iv);
  cipher.setAAD(Buffer.from(aad, "utf8"));
  const body = Buffer.concat([cipher.update(plaintext, "utf8"), cipher.final()]);
  return SEAL_PREFIX + b64url(Buffer.concat([iv, body, cipher.getAuthTag()]));
}

/** The plaintext of a sealed value, or null when it is missing, malformed, sealed with another key or for another aad. */
export function unseal(key: Buffer | null, value: string | undefined | null, aad: string): string | null {
  if (!key || !value || !value.startsWith(SEAL_PREFIX)) return null;
  try {
    const raw = Buffer.from(value.slice(SEAL_PREFIX.length), "base64url");
    if (raw.length < IV_BYTES + TAG_BYTES) return null;
    const decipher = createDecipheriv("aes-256-gcm", key, raw.subarray(0, IV_BYTES));
    decipher.setAAD(Buffer.from(aad, "utf8"));
    decipher.setAuthTag(raw.subarray(raw.length - TAG_BYTES));
    return Buffer.concat([decipher.update(raw.subarray(IV_BYTES, raw.length - TAG_BYTES)), decipher.final()]).toString("utf8");
  } catch {
    return null;
  }
}

/** HMAC-SHA256 of `message`, base64url. */
export function mark(key: Buffer, message: string): string {
  return b64url(createHmac("sha256", key).update(message, "utf8").digest());
}

/** Constant-time equality of two strings (false when the lengths differ). */
export function sameText(a: string, b: string): boolean {
  const x = Buffer.from(a, "utf8");
  const y = Buffer.from(b, "utf8");
  return x.length === y.length && timingSafeEqual(x, y);
}

/** "<unix seconds>.<hex HMAC(key, '<ts>\n<sha256 hex of body>')>": the X-Staff-Security-Proof header. */
export function bffProof(key: Buffer, body: string, nowS: number): string {
  const ts = String(Math.floor(nowS));
  const digest = createHash("sha256").update(body, "utf8").digest("hex");
  return `${ts}.${createHmac("sha256", key).update(`${ts}\n${digest}`, "utf8").digest("hex")}`;
}

// A token minted "in the future" by this much still counts (clock skew between Cognito and the task).
const CLOCK_SKEW_S = 60; // technical-constant: clock skew allowance, not a policy value

function epochSeconds(value: unknown): number | null {
  const t = typeof value === "number" ? value : typeof value === "string" ? Number(value) : NaN;
  return Number.isFinite(t) && t > 0 ? t : null;
}

/** True when `authTime` (the token's auth_time claim, unix seconds) is at most `maxAgeS` old. */
export function signedInRecently(authTime: unknown, nowS: number, maxAgeS: number): boolean {
  const t = epochSeconds(authTime);
  return t !== null && t <= nowS + CLOCK_SKEW_S && nowS - t <= maxAgeS;
}

/**
 * True when the sign-in (`authTime`) happened at or after `startedAtS` (the moment the step-up started, kept in the
 * sealed transaction cookie), within the clock skew allowance: a sign-in made BEFORE "Confirm it's me" was clicked,
 * however recent, is not a step-up.
 */
export function signedInSince(authTime: unknown, startedAtS: unknown): boolean {
  const t = epochSeconds(authTime);
  const start = epochSeconds(startedAtS);
  return t !== null && start !== null && t >= start - CLOCK_SKEW_S;
}
