"use client";
// app/admin/tenants/_components/useTenantDetails.ts
// GET /admin/tenants/<id>/details, shared by the sections of Tenant 360 that read it (Tours, Pipeline, API usage, Brand
// & voice, the all-time figure of Usage & billing). AA-1308: a section asks when it is opened; the page itself does not.

import { useQuery } from "@tanstack/react-query";
import type { ColourLevels } from "@/lib/pageLimits";

export interface RewrittenTour {
  version_id: string; tour_name: string; country: string | null;
  quality_score: number | null; version_number: number;
  status: string; created_at: string;
}
export interface PipelineRun {
  run_id: string; started_at: string; tours_processed: number;
  tours_passed: number; llm_model: string | null;
  llm_cost_usd: number | null; status: string;   // AA-1035: null for support
}
export interface TenantDetails {
  summary: {
    total_rewrites: number; total_llm_cost_usd: number | null;   // AA-1035: null for support
    api_calls_this_month: number; quota_pct: number;
    plan_name: string; member_since: string;
    tours_view?: string; pipeline_note?: string | null;
    pipeline_runs_shown?: number;   // AA-1127: the runs list is the newest N
  };
  pagination?: { page: number; page_size: number; total: number };
  rewritten_tours: RewrittenTour[];
  pipeline_runs: PipelineRun[];
  api_usage: { total_calls: number; quota_used: number; quota_total: number; rate_limit_per_min: number;
    quota_levels?: ColourLevels };
  brand_rules: {
    system_prompt: string | null; style_guide: string | null; forbidden_words: string[];
    version_count: number; last_updated: string | null;
    // AA-557 J.24 — full field set, same table Tenant Portal's own Brand Identity page reads/writes.
    brand_name: string; brand_type: string; core_idea: string;
    customer_segment: string; customer_mindset: string;
    voice_examples: string[]; good_examples: string; target_markets: string[];
    default_cta?: string;
  };
}

export const TOURS_PAGE_SIZE = 25;

/** The forbidden words arrive as a list, or as its JSON text from an older row. */
function wordList(value: unknown): string[] {
  if (Array.isArray(value)) return value;
  if (typeof value !== "string" || !value) return [];
  try {
    const list = JSON.parse(value);
    return Array.isArray(list) ? list : [];
  } catch { return []; }
}

export function tenantDetailsKey(tenantId: string) {
  return ["tenant-details", tenantId] as const;
}

export function useTenantDetails(tenantId: string, toursPage = 1) {
  return useQuery({
    queryKey: [...tenantDetailsKey(tenantId), toursPage],
    placeholderData: (prev: TenantDetails | undefined) => prev,
    queryFn: async () => {
      const res = await fetch(`/api/admin/tenants/${tenantId}/details?page=${toursPage}&page_size=${TOURS_PAGE_SIZE}`);
      if (!res.ok) throw new Error(String(res.status));
      const d = (await res.json()) as TenantDetails;
      return d.brand_rules ? { ...d, brand_rules: { ...d.brand_rules, forbidden_words: wordList(d.brand_rules.forbidden_words) } } : d;
    },
  });
}
