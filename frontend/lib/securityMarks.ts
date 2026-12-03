// frontend/lib/securityMarks.ts
// AA-1366 (root ADR 0006d) — the marks that carry the Security page's set-up decision between its steps
// (lib/securityRoutes.ts): set up vs replace is decided once, at totp/start, and later steps read it from an httpOnly
// cookie bound to the step-up token instead of re-reading Cognito (VerifySoftwareToken itself changes the TOTP state).
// No Next.js import: testable with node --test.
import { createHash } from "node:crypto";

/** Set up (no authenticator before totp/start) or replace (one was on). */
export type TotpMode = "enrol" | "reset";

/**
 * A mark bound to the step-up token and a label. The token sits only in an httpOnly cookie, so the browser cannot
 * compute the mark of another label (another mode) itself; no extra signing key is needed.
 */
export function stepMark(token: string, label: string): string {
  return createHash("sha256").update(`${label}\n${token}`).digest("hex").slice(0, 32);
}

/** The cookie value carrying the mode decided at totp/start. */
export function startMark(token: string, mode: TotpMode): string {
  return `${mode}.${stepMark(token, `start:${mode}`)}`;
}

/** The mode of a start mark, or null when it is missing, malformed or belongs to another step-up session. */
export function modeOf(token: string, value: string | undefined): TotpMode | null {
  if (!value) return null;
  const mode = value.slice(0, value.indexOf("."));
  if (mode !== "enrol" && mode !== "reset") return null;
  return value === startMark(token, mode) ? mode : null;
}
