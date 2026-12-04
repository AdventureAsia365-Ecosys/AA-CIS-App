// frontend/lib/webVitals.ts — AA-1201 (S304): types and pure helpers of the admin page Platform › Web Vitals
// (app/admin/platform/web-vitals). The answer shape is api/services/web_vitals.py summary(); tested by
// lib/webVitals.test.mjs. No React here.

export const VITALS_PATH = "/api/admin/platform/web-vitals";
export const WEB_VITALS_SETTINGS_HREF = "/admin/platform/settings?app=cis&area=web_vitals";
export const VITAL_APPS = ["cis", "booking", "crm", "tripplanner"] as const;
export type VitalApp = (typeof VITAL_APPS)[number];
export type VitalMetricName = "LCP" | "INP" | "CLS" | "FCP" | "TTFB";
export type VitalRating = "good" | "needs_improvement" | "poor" | "few";

export interface VitalCell {
  p75: number | null;
  n: number;
  rating: VitalRating;
}

export interface VitalThreshold {
  good: number;
  poor: number;
  unit: string;
  good_key: string;
  poor_key: string;
}

export interface VitalsResp {
  window: { days: number; from: string; to: string; max_days: number };
  filter: { app: VitalApp | null; route: string | null };
  apps_known: VitalApp[];
  metrics: VitalMetricName[];
  thresholds: Record<VitalMetricName, VitalThreshold>;
  min_samples: number;
  sample_pct: number;
  apps: { app: VitalApp; samples: number; metrics: Partial<Record<VitalMetricName, VitalCell>> }[];
  daily: { day: string; app: VitalApp; metrics: Partial<Record<VitalMetricName, VitalCell>> }[];
  routes: { app: VitalApp; route: string; samples: number; metrics: Partial<Record<VitalMetricName, VitalCell>> }[];
}

/** The kit Badge tone of a rating. */
export function ratingTone(r: VitalRating | undefined): "success" | "warning" | "danger" | "neutral" {
  return r === "good" ? "success" : r === "needs_improvement" ? "warning" : r === "poor" ? "danger" : "neutral";
}

/** A metric value as people read it: seconds from one second for the time metrics, milliseconds below; CLS with three
 * decimals. */
export function fmtVital(metric: VitalMetricName, v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  if (metric === "CLS") return v.toFixed(3);
  return v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`;
}

/** The API query of the page state (days always; app and route when picked). */
export function vitalsQuery(q: { days: number; app: VitalApp | null; route: string | null }): string {
  const p = new URLSearchParams({ days: String(q.days) });
  if (q.app) p.set("app", q.app);
  if (q.route) p.set("route", q.route);
  return p.toString();
}
