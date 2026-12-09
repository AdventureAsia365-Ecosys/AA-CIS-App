// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/Money.tsx
// AA-994 S4a — money on screen, upstreamed from AA-Booking `ui/booking/Money.tsx`: always an amount plus its ISO code,
// never a bare "$" ("1,845.00 USD" next to "2,390.50 EUR"), tabular figures, never wrapped. Formatting is
// core/format.ts `formatMoney`, in the UI language. AA-1248: the one money rule's `form` sets the precision by where
// the amount sits: "cents" (default: tables, totals), "whole" (KPI tiles, `compact` from a thousand), "unit" (a price
// per call or per 1K tokens, the only place with sub-cent digits; `per` names the unit).

import type { CSSProperties } from "react";
import { formatMoney, type MoneyForm } from "./format";
import { K } from "./tokens";
import { useLang } from "./useI18n";

export function Money({
  amount,
  currency,
  form,
  per,
  signed,
  compact,
  strong = false,
  style,
  className,
}: {
  /** A decimal string from the API (or a number); empty / unreadable shows "—". */
  amount: string | number | null | undefined;
  currency: string | null | undefined;
  /** The precision by where the amount sits (AA-1248): "cents" (default), "whole" (a tile), "unit" (a unit price). */
  form?: MoneyForm;
  /** The unit of a "unit" amount, in the UI language: "0.0042 USD per call". */
  per?: string;
  /** "+12.00 USD" for a change. */
  signed?: boolean;
  /** "whole" form: "12.3K USD" from a thousand. */
  compact?: boolean;
  /** Semibold ink (a total). */
  strong?: boolean;
  style?: CSSProperties;
  /** For Tailwind apps (Booking); inline-style apps leave it out. */
  className?: string;
}) {
  const lang = useLang();
  return (
    <span
      className={className}
      style={{
        fontVariantNumeric: "tabular-nums",
        whiteSpace: "nowrap",
        ...(strong ? { fontWeight: 600, color: K.ink } : {}),
        ...style,
      }}
    >
      {formatMoney(amount, currency, lang, { form, per, signed, compact })}
    </span>
  );
}
