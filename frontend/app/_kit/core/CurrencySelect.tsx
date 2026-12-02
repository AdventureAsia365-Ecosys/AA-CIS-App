// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/CurrencySelect.tsx
// AA-1219 — the one currency picker of every app, and the "Not enabled" mark for amounts in a currency the platform has
// closed. Both read the enabled currencies (CIS Platform › Settings › Enabled currencies, AA-1191) from
// `EnabledCurrenciesProvider` (core/useEnabledCurrencies.ts), or from the `enabled` prop when a server page already
// holds the list.
//
//   <Field label="Selling currency"><CurrencySelect value={c} onChange={(e) => setC(e.target.value)} /></Field>
//   <CurrencySelect name="currency" defaultValue={saved.currency} allowed={api.selling} />   // uncontrolled form
//   <Money amount={v.total} currency={v.currency} /> <CurrencyNotEnabled code={v.currency} />
//
// - Offers the enabled currencies only (USD first), narrowed to `allowed` when the field accepts fewer (an engine's
//   own list, served by the app's API: never a literal array in a page, core/check-currency-literals.mjs).
// - A stored value that is not offered stays on screen as a last, disabled option "VND (not enabled)": the record is
//   shown as it is and the user picks an offered currency to change it. Nothing is relabelled silently. A stored value
//   that is enabled but outside `allowed` reads "EUR (not offered here)", or the field's own `notOfferedLabel`
//   ("EUR (no FX rate today)").
// - Every native <select> prop passes through to the kit `Select` (value, onChange, name, disabled, aria-*, size…).

import type { CSSProperties } from "react";
import { currencyChoices, currencyNotEnabled } from "./currency";
import { CURRENCY_MESSAGES } from "./currency.messages";
import { Select, type SelectProps } from "./FormControls";
import { Badge } from "./primitives";
import { useEnabledCurrencies } from "./useEnabledCurrencies";
import { useT } from "./useI18n";

export type CurrencySelectProps = Omit<SelectProps, "options" | "children" | "placeholder"> & {
  /** The codes this field accepts (an engine's list from the app's API); default: every enabled currency. */
  allowed?: readonly string[] | null;
  /** The enabled list itself, for a page that holds it (a server page); default: the provider's. */
  enabled?: readonly unknown[] | null;
  /** The label of a stored value that is enabled but outside `allowed` (default "<code> (not offered here)"). */
  notOfferedLabel?: (code: string) => string;
};

export function CurrencySelect({ allowed, enabled, notOfferedLabel, value, defaultValue, ...rest }: CurrencySelectProps) {
  const t = useT(CURRENCY_MESSAGES);
  const fromProvider = useEnabledCurrencies();
  const current = typeof value === "string" ? value : typeof defaultValue === "string" ? defaultValue : null;
  const choices = currencyChoices(enabled ?? fromProvider, { allowed, current });
  return (
    <Select
      {...rest}
      value={value}
      defaultValue={defaultValue}
      options={
        choices.length
          ? choices.map((c) => ({
              value: c.code,
              label: c.selectable
                ? c.code
                : c.reason === "not_offered"
                  ? (notOfferedLabel ?? ((code: string) => t("notOfferedOption", code)))(c.code)
                  : t("notEnabledOption", c.code),
              disabled: !c.selectable,
            }))
          : [{ value: "", label: t("noneOffered"), disabled: true }]
      }
    />
  );
}

/** A small "Not enabled" mark next to an amount stored in a currency the platform has not enabled; nothing otherwise. */
export function CurrencyNotEnabled({
  code,
  enabled,
  style,
}: {
  code: string | null | undefined;
  enabled?: readonly unknown[] | null;
  style?: CSSProperties;
}) {
  const t = useT(CURRENCY_MESSAGES);
  const fromProvider = useEnabledCurrencies();
  if (!code || !currencyNotEnabled(code, enabled ?? fromProvider)) return null;
  return (
    <span title={t("notEnabledTitle", code.trim().toUpperCase())} style={{ marginLeft: 6, ...style }}>
      <Badge tone="warning" dot={false}>{t("notEnabled")}</Badge>
    </span>
  );
}
