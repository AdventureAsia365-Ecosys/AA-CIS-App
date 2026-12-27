// frontend/lib/staffResetSignIn.ts
// AA-1373 (root ADR 0006e) — "Reset sign-in" on Platform › Staff: the pure rules of the action, unit-tested in
// staffResetSignIn.test.mjs. The CIS API is the authority (api/services/staff_sign_in_reset.py,
// POST /admin/platform/staff/{id}/reset-sign-in): an owner on a company sign-in turns off another person's
// authenticator app and signs them out everywhere; the person then signs in with the e-mail code and sets up a new
// authenticator on /security. The password does not change.
// Type imports only: testable with node --test.

/** The longest reason kept (api/services/staff_sign_in_reset.REASON_MAX). The shortest is a setting: lib/pageLimits.ts. */
// technical-constant: the audit row holds 500 characters
export const REASON_MAX = 500;

import type { ReasonRule } from "./pageLimits";

export const resetPath = (staffId: string) => `/api/admin/platform/staff/${encodeURIComponent(staffId)}/reset-sign-in`;

/** The account fields the action reads (a subset of the Staff page's StaffAccount). */
export interface ResetTarget {
  id: string;
  email: string | null;
  is_active: boolean;
  breakglass: boolean;
}

/** Why the action is not offered for this account (null: it is). Mirrors the API's refusals. */
export type ResetBlock = "self" | "breakglass" | "no_email" | "inactive";

export function resetBlockedWhy(target: ResetTarget, selfId: string | null): ResetBlock | null {
  if (target.breakglass) return "breakglass";
  if (selfId && selfId === target.id) return "self";
  if (!target.email) return "no_email";
  if (!target.is_active) return "inactive";
  return null;
}

/** The reason as the API cleans it: whitespace collapsed, invisible characters out. */
export function cleanReason(reason: string): string {
  return reason.replace(/[​-‏‪-‮⁠-⁩﻿]/g, "").replace(/[\x00-\x1f\x7f-\x9f\s]+/g, " ").trim();
}

/** Is the cleaned reason as long as the high-impact rule asks? */
export function reasonOk(reason: string, rule: ReasonRule): boolean {
  return rule.ok(cleanReason(reason));
}

/** What the page tells the owner after the call (keys of the reset messages). */
export type ResetResultKey =
  | "done" | "doneNoMail" | "notConfigured" | "failed" | "self" | "breakglass" | "inactive" | "noEmail" | "reasonShort"
  | "notOwner" | "notFound" | "network" | "error";

export interface ResetResult {
  ok: boolean;
  key: ResetResultKey;
  /** The API's own sentence, shown when no translated message fits. */
  detail?: string;
}

const DETAIL_KEYS: Array<[RegExp, ResetResultKey]> = [
  [/your own sign-in/i, "self"],
  [/break-glass/i, "breakglass"],
  [/disabled; enable it/i, "inactive"],
  [/no work email/i, "noEmail"],
  [/at least \d+ characters/i, "reasonShort"],
  [/platform owner/i, "notOwner"],
  [/not found/i, "notFound"],
];

/** The answer of a call that reached the reset itself (200 / 503 / 502), or null for a refusal. */
function resetAnswer(status: number, body: Record<string, unknown>, detail?: string): ResetResult | null {
  if (status === 200 && body.status === "ok") return { ok: true, key: body.notice === "queued" ? "done" : "doneNoMail" };
  if (status === 503 && body.status === "reset_not_configured") return { ok: false, key: "notConfigured", detail };
  if (status === 502 && body.status === "reset_failed") return { ok: false, key: "failed", detail };
  return null;
}

/** A refusal, by the API's sentence (unknown sentences are shown as sent). */
function refusal(detail?: string): ResetResult {
  const hit = detail ? DETAIL_KEYS.find(([re]) => re.test(detail)) : undefined;
  return { ok: false, key: hit ? hit[1] : "error", detail };
}

/** Maps the API answer to a message key. `body` is the parsed JSON (or {}). */
export function resetResult(status: number, body: Record<string, unknown>): ResetResult {
  const detail = typeof body.detail === "string" ? body.detail : undefined;
  return resetAnswer(status, body, detail) ?? refusal(detail);
}

/** POST the reset through the BFF. Never throws. */
export async function postReset(staffId: string, reason: string, fetcher: typeof fetch = fetch): Promise<ResetResult> {
  let res: Response;
  try {
    res = await fetcher(resetPath(staffId), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason: cleanReason(reason) }),
    });
  } catch {
    return { ok: false, key: "network" };
  }
  const body = (await res.json().catch(() => ({}))) as Record<string, unknown>;
  return resetResult(res.status, body && typeof body === "object" ? body : {});
}
