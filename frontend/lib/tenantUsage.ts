// frontend/lib/tenantUsage.ts
// AA-1308: this month's use against the plan's quota, for the Tenants list and the facts of Tenant 360. The API sends
// null for a quota the plan does not set and plan_attached false for a tenant without a plan (AA-798): both are said in
// words, never shown as a number. Pure (lib/tenantUsage.test.mjs).

/** The value a plan carries for "unlimited" (the catalogue's convention, also read by the billing section). */
export const UNLIMITED_QUOTA = 999999;   // technical-constant: a marker in the plan data, not a limit

/** All of a quota is used. */
const FULL_PCT = 100;   // technical-constant: the whole of the quota by definition, not a warning level

export type QuotaTone = "ok" | "warning" | "danger";

/** The tours quota has no warning levels in Platform settings: only a fully used one is marked. */
export function fullTone(pct: number): QuotaTone {
  return pct >= FULL_PCT ? "danger" : "ok";
}

export type QuotaWord = "full" | "near" | "high";

/** The state of a quota in words, next to its colour: null while there is nothing to say. */
export function quotaWord(pct: number, tone: QuotaTone): QuotaWord | null {
  if (pct >= FULL_PCT) return "full";
  return { danger: "near", warning: "high", ok: null }[tone] as QuotaWord | null;
}

export type QuotaUse =
  | { kind: "no_plan" }
  | { kind: "no_quota"; used: number }
  | { kind: "unlimited"; used: number }
  | { kind: "quota"; used: number; quota: number; pct: number; tone: QuotaTone };

export function quotaUse(
  planAttached: boolean | undefined, used: number, quota: number | null, pct: number, toneOf: (pct: number) => QuotaTone,
): QuotaUse {
  if (planAttached === false) return { kind: "no_plan" };
  if (quota == null) return { kind: "no_quota", used };
  if (quota >= UNLIMITED_QUOTA) return { kind: "unlimited", used };
  return { kind: "quota", used, quota, pct, tone: toneOf(pct) };
}
