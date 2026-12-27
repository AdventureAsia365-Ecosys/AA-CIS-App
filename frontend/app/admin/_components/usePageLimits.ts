"use client";
// AA-1255 — the policy limits of the admin pages (GET /admin/page-limits, lib/pageLimits.ts): one shared read for every
// form that names a least reason length, a session length or a batch size. A page never carries its own number.
import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { PAGE_LIMITS_API, reasonRuleOf, type PageLimits, type ReasonKind, type ReasonRule } from "@/lib/pageLimits";
import { PAGE_LIMIT_MESSAGES } from "@/lib/pageLimits.messages";
import { apiGet, useT } from "../../_kit";

/** The limits in force, undefined until loaded or when they cannot be read (the API still enforces them). */
export function usePageLimits(): PageLimits | undefined {
  const q = useQuery({
    queryKey: ["page-limits"],
    queryFn: () => apiGet<PageLimits>(PAGE_LIMITS_API),
    staleTime: 60_000,
    retry: false,
  });
  return q.data;
}

/** The limits of one AI batch (undefined: not loaded). */
export function useBatchLimits(): PageLimits["ai_batch"] | undefined {
  return usePageLimits()?.ai_batch;
}

/** The "view as" limits, and the longest session as a number for a text (null: not loaded). */
export function useViewLimits(): { view: PageLimits["view_as"] | undefined; maxMinutes: number | null } {
  const view = usePageLimits()?.view_as;
  return { view, maxMinutes: view ? view.max_minutes : null };
}

/** A reason rule with the words of its length, in the page's language ("20 to 500 characters"). */
export interface ReasonText extends ReasonRule { range: string }

export function useReasonRule(kind: ReasonKind = "ordinary", max?: number): ReasonText {
  const limits = usePageLimits();
  const t = useT(PAGE_LIMIT_MESSAGES);
  return useMemo(() => {
    const rule = reasonRuleOf(limits, kind, max);
    return { ...rule, range: rule.min === null ? t("upTo", rule.max) : t("range", rule.min, rule.max) };
  }, [limits, kind, max, t]);
}
