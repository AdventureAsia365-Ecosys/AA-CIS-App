"use client";
// app/admin/tenant-qa/review-log/useCheckName.ts — AA-1309: what a check of a tour rewrite is called. The API sends its
// code ("structural:FORBIDDEN_WORD", "grounding:novel_numeric_claim"); a person reads the name and finds the code on
// hover. A code without a name here is shown in words rather than hidden.

import { useCallback } from "react";
import { useT } from "../../../_kit";
import { CHECK } from "./messages";

export function useCheckName(): (id: string) => string {
  const t = useT(CHECK) as unknown as (key: string) => string;
  return useCallback((id) => {
    const code = id.slice(id.indexOf(":") + 1);
    if (Object.hasOwn(CHECK.en, code)) return t(code);
    if (id.startsWith("t5_atomize:")) return t("atomize");
    const words = code.replaceAll("_", " ").toLowerCase().trim();
    return words ? words[0].toUpperCase() + words.slice(1) : id;
  }, [t]);
}
