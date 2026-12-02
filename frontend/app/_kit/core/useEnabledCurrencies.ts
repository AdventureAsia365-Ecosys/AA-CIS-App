// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/useEnabledCurrencies.ts
// AA-1219 — the enabled currencies (CIS Platform › Settings › Enabled currencies, AA-1191) for React. The app reads the
// setting through its own API once, near the root, and hands the list to ONE provider:
//   <EnabledCurrenciesProvider currencies={q.data?.enabled}>…</EnabledCurrenciesProvider>
// and every currency control reads it:
//   const enabled = useEnabledCurrencies();          // ["USD"] (USD first, always)
//   <CurrencySelect value={c} onChange={setC} />      // core/CurrencySelect.tsx, offers only `enabled`
// Outside a provider, before the answer and after a failed read the list is USD only: a page never offers a currency
// the platform has not enabled. Pure rules: core/currency.ts.

import { createContext, createElement, useContext, useMemo, type ReactNode } from "react";
import { normaliseCurrencies } from "./currency";

const USD_ONLY: readonly string[] = Object.freeze(normaliseCurrencies(null));
const EnabledCurrenciesContext = createContext<readonly string[]>(USD_ONLY);

export function EnabledCurrenciesProvider({
  currencies,
  children,
}: {
  /** The enabled codes as the app's API serves them; undefined / null while unknown (USD only meanwhile). */
  currencies: readonly unknown[] | null | undefined;
  children?: ReactNode;
}) {
  const key = (currencies ?? []).map(String).join(",");
  // The key, not the array, decides: a refetch with the same answer keeps the same list (no re-render of every picker).
  const value = useMemo(() => Object.freeze(normaliseCurrencies(key ? key.split(",") : null)), [key]);
  return createElement(EnabledCurrenciesContext.Provider, { value }, children);
}

/** The enabled currencies, USD first; USD only outside a provider. */
export function useEnabledCurrencies(): readonly string[] {
  return useContext(EnabledCurrenciesContext);
}
