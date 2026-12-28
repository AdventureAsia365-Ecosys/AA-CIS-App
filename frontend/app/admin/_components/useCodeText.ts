"use client";
// app/admin/_components/useCodeText.ts — AA-1314: the UI-language text of a code the API sends (a status, a reason);
// an unknown code shows as it is. Was useLookup of the Place cards page.

import { useCallback } from "react";
import { useT } from "../../_kit";
import type { Catalog, Messages } from "../../_kit/core/i18n";

const has = <T extends object>(o: T, k: string): k is Extract<keyof T, string> => Object.prototype.hasOwnProperty.call(o, k);

export function useCodeText<E extends Catalog>(messages: Messages<E>): (code: string | null | undefined) => string {
  const t = useT(messages) as unknown as (key: string) => string;
  return useCallback((code) => (code && has(messages.en, code) ? t(code) : code ?? ""), [t, messages]);
}
