// frontend/lib/numberFormat.ts
// AA-1127 C3 (S283 UI audit, Jobs and Jev decisions) — one way to print counts on the admin pages: thousands
// separators in the UI language (en-GB "744,707", vi-VN "744.707"). Money is the kit's one money rule (AA-1248:
// formatUsd / formatMoney / Money in app/_kit/core/format.ts), never a formatter here. Pure, tested in
// lib/aa1127C3.test.mjs.

export type NumLang = "en" | "vi";

const LOCALE: Readonly<Record<NumLang, string>> = { en: "en-GB", vi: "vi-VN" };

/** A count with thousands separators in the UI language; "—" when missing. */
export function fmtCount(n: number | null | undefined, lang: NumLang = "en"): string {
  if (n == null || !Number.isFinite(n)) return "—";
  return new Intl.NumberFormat(LOCALE[lang] ?? "en-GB", { maximumFractionDigits: 0 }).format(n);
}
