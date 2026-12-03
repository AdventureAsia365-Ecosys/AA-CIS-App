// frontend/lib/securityMarks.ts
// AA-1366 (root ADR 0006d) — the marks that carry the Security page's set-up decision between its steps
// (lib/securityRoutes.ts): set up vs replace is decided once, at totp/start, and later steps read it from an httpOnly
// cookie bound to the step-up token instead of re-reading Cognito (VerifySoftwareToken itself changes the TOTP state).
// No Next.js import: testable with node --test.
import { mark, sameText } from "./securitySeal.ts";

/** Set up (no authenticator before totp/start) or replace (one was on). */
export type TotpMode = "enrol" | "reset";

/**
 * A mark bound to the step-up token and a label: HMAC-SHA256 with a server-only key (lib/cognitoSelfService.ts
 * securityKey, label security-step-mark). Even someone who holds the step-up token cannot compute the mark of another
 * label (another mode): the key never leaves the server.
 */
export function stepMark(key: Buffer, token: string, label: string): string {
  return mark(key, `${label}\n${token}`);
}

/** The cookie value carrying the mode decided at totp/start. */
export function startMark(key: Buffer, token: string, mode: TotpMode): string {
  return `${mode}.${stepMark(key, token, `start:${mode}`)}`;
}

/** The mode of a start mark, or null when it is missing, malformed or belongs to another step-up session or key. */
export function modeOf(key: Buffer | null, token: string, value: string | undefined): TotpMode | null {
  if (!key || !value) return null;
  const mode = value.slice(0, value.indexOf("."));
  if (mode !== "enrol" && mode !== "reset") return null;
  return sameText(value, startMark(key, token, mode)) ? mode : null;
}

/** True when `value` is the mark of `label` for this token (constant-time). */
export function hasMark(key: Buffer | null, token: string, label: string, value: string | undefined): boolean {
  return !!key && !!value && sameText(value, stepMark(key, token, label));
}
