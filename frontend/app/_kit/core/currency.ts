// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/currency.ts
// AA-1219 — the enabled currencies, one rule for every app (CIS admin, Booking admin, CRM web, Content studio).
// The platform shows and accepts only the currencies of one administrator setting (CIS Platform › Settings › Enabled
// currencies, AA-1191; USD only for now, tech lead S295). USD is the base currency and is always enabled. A currency
// that is not enabled is hidden from every picker, never dropped: a value already stored in it stays visible (marked
// "not enabled") so nothing is silently relabelled.
//
// Each app reads the setting through its own API (CIS admin, Booking `GET /booking/currencies`, CRM `GET /currencies`)
// and hands the list to `EnabledCurrenciesProvider` (core/useEnabledCurrencies.ts) or straight to `CurrencySelect`.
// This file is the pure part: no React, no import, so unit tests load it with Node's type stripping.
//
// Currency lists live here or come from an API: an app never keeps a literal array of currency codes
// (core/check-currency-literals.mjs fails on one).

/** The base currency: every price has it, it is never disabled. */
export const BASE_CURRENCY = "USD";

/** One ISO 4217 code, upper-cased and trimmed; "" when it is not three letters. */
export function currencyCode(value: unknown): string {
  const code = typeof value === "string" ? value.trim().toUpperCase() : "";
  return /^[A-Z]{3}$/.test(code) ? code : "";
}

/** The enabled currencies as the platform serves them: USD first, then every other code in its order, upper-cased,
 *  without duplicates or bad codes. USD only for a missing or unreadable answer (a failed read never opens a currency
 *  the platform has closed). */
export function normaliseCurrencies(list?: readonly unknown[] | null): string[] {
  const out = [BASE_CURRENCY];
  for (const v of list ?? []) {
    const code = currencyCode(v);
    if (code && !out.includes(code)) out.push(code);
  }
  return out;
}

/** Whether `code` is enabled (USD always is). */
export function isCurrencyEnabled(code: string | null | undefined, enabled?: readonly unknown[] | null): boolean {
  const c = currencyCode(code);
  return !!c && normaliseCurrencies(enabled).includes(c);
}

/** A stored value in a currency that is not enabled: worth a "not enabled" mark next to the amount. Empty = false. */
export function currencyNotEnabled(code: string | null | undefined, enabled?: readonly unknown[] | null): boolean {
  const c = currencyCode(code);
  return !!c && !normaliseCurrencies(enabled).includes(c);
}

export interface CurrencyChoice {
  code: string;
  /** False for the stored value kept on screen although it is not offered (not enabled, or outside `allowed`). */
  selectable: boolean;
  /** Why a kept value is not selectable: `not_enabled` (the platform has not enabled it) or `not_offered` (enabled,
   *  but this field does not take it: outside `allowed`, e.g. no FX rate today). Absent on a selectable choice. */
  reason?: "not_enabled" | "not_offered";
}

/**
 * The options of a currency picker: the enabled currencies, narrowed to `allowed` when the field accepts fewer (an
 * engine's selling currencies, from the app's API), USD first. The `current` value is kept as a last, not selectable
 * option when it is not offered, so a stored value is shown as it is and never silently replaced.
 * `allowed` without USD and without any enabled code: the list is empty but for `current` (the page says why).
 */
export function currencyChoices(
  enabled?: readonly unknown[] | null,
  options: { allowed?: readonly unknown[] | null; current?: string | null } = {},
): CurrencyChoice[] {
  const on = normaliseCurrencies(enabled);
  const allowed = options.allowed ? new Set(options.allowed.map(currencyCode).filter(Boolean)) : null;
  const offered = allowed ? on.filter((c) => allowed.has(c)) : on;
  const out: CurrencyChoice[] = offered.map((code) => ({ code, selectable: true }));
  const current = currencyCode(options.current);
  if (current && !offered.includes(current)) {
    out.push({ code: current, selectable: false, reason: on.includes(current) ? "not_offered" : "not_enabled" });
  }
  return out;
}

/** The codes a picker offers (the selectable choices). */
export function offeredCurrencies(
  enabled?: readonly unknown[] | null,
  allowed?: readonly unknown[] | null,
): string[] {
  return currencyChoices(enabled, { allowed }).map((c) => c.code);
}

/** The value a new record starts with: `preferred` when it is offered, else the first offered code (USD while USD is
 *  offered), else "" (nothing can be chosen). */
export function defaultCurrency(
  enabled?: readonly unknown[] | null,
  options: { allowed?: readonly unknown[] | null; preferred?: string | null } = {},
): string {
  const offered = offeredCurrencies(enabled, options.allowed);
  const preferred = currencyCode(options.preferred);
  if (preferred && offered.includes(preferred)) return preferred;
  return offered[0] ?? "";
}
