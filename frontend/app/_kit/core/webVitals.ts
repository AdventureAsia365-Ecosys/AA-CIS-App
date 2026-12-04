// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/webVitals.ts — AA-1201 (S304): the pure part of the Web Vitals reporter (no imports, so the server
// route of every app and the node tests can use it; WebVitalsReporter.tsx is the React part).
//
// Flow. WebVitalsReporter collects LCP, INP, CLS, FCP and TTFB of a page view (next/web-vitals) into a queue and, when
// the page is hidden, sends ONE report per route to its own app's server route with navigator.sendBeacon. That route
// calls forwardBody() (it adds the app id, its own site origin and the commit it runs; the browser never chooses them)
// and posts the result to the CIS ingest POST /content/web-vitals/v1/samples. CIS checks the origin, the size, the
// shape and the rate, samples the page view (setting cis.web_vitals.sample_pct) and stores the numbers; the CIS admin
// page Platform › Web Vitals shows the 75th percentile per app, route and day.
//
// Privacy: no user id, no session id, no query string. The route has id-like segments replaced by ":id" here and again
// by CIS (api/services/web_vitals.py normalize_route, the same rules; tests read one fixture). The page view id is a
// random value made per page load, used by CIS only to keep or drop the whole page view, never stored.

/** The five metrics the reporter sends; any other name from next/web-vitals is ignored. */
export const WEB_VITAL_NAMES = ["LCP", "INP", "CLS", "FCP", "TTFB"] as const;
export type WebVitalName = (typeof WEB_VITAL_NAMES)[number];
export type DeviceClass = "mobile" | "tablet" | "desktop";

const NAV_TYPES = new Set(["navigate", "reload", "back-forward", "back-forward-cache", "prerender", "restore"]);
/** Technical constants equal to the CIS table checks (CIS 522); CIS checks them again. */
const ROUTE_MAX_CHARS = 200;
const ROUTE_MAX_SEGMENTS = 12;
/** The largest body a server route forwards: the upper bound of the CIS setting cis.web_vitals.max_body_bytes, which
 * CIS applies itself (a smaller value there refuses the report). */
export const FORWARD_MAX_BYTES = 16384;
/** The CIS ingest path, under the CIS API base URL of each app. */
export const WEB_VITALS_INGEST_PATH = "/content/web-vitals/v1/samples";
/** The header that names the app to the CIS rate limiter before the body is read. */
export const WEB_VITALS_APP_HEADER = "X-Web-Vitals-App";
export type WebVitalsApp = "cis" | "booking" | "crm" | "tripplanner";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const DIGITS = /^\d+$/;
const HEX_ID = /^(?=.*\d)[0-9a-f]{8,}$/i;
const LONG_TOKEN = /^(?=.*\d)[A-Za-z0-9_.~-]{20,}$/;

function idLike(segment: string): boolean {
  return UUID.test(segment) || DIGITS.test(segment) || HEX_ID.test(segment) || LONG_TOKEN.test(segment)
    || segment.includes("@") || segment.includes("%");
}

/** The route of a page path: no query or fragment, id-like segments (UUID, digits, hex ids, long tokens, anything with
 * "@" or "%") as ":id", at most 12 segments and 200 characters. Same rules as CIS normalize_route. */
export function normalizeRoute(path: string | null | undefined): string {
  const text = String(path || "/").split("?", 1)[0].split("#", 1)[0];
  const parts = text.split("/").filter(Boolean);
  const cut = parts.length > ROUTE_MAX_SEGMENTS;
  const kept = parts.slice(0, ROUTE_MAX_SEGMENTS).map((p) => (idLike(p) ? ":id" : p));
  const route = "/" + kept.join("/") + (cut ? "/…" : "");
  return route.length <= ROUTE_MAX_CHARS ? route : route.slice(0, ROUTE_MAX_CHARS - 1) + "…";
}

/** mobile under 768 px of viewport width, tablet under 1024 px, else desktop (the kit's layout steps). */
export function deviceClass(width: number): DeviceClass {
  if (width < 768) return "mobile";
  if (width < 1024) return "tablet";
  return "desktop";
}

/** A random page view id (32 hex characters), never derived from the user. */
export function newNavId(random: (bytes: Uint8Array) => Uint8Array = (b) => crypto.getRandomValues(b)): string {
  return Array.from(random(new Uint8Array(16)), (x) => x.toString(16).padStart(2, "0")).join("");
}

export interface VitalMetric {
  name: string;
  value: number;
  id: string;
  navigationType?: string;
}

export interface WebVitalsReport {
  nav_id: string;
  route: string;
  device: DeviceClass;
  nav_type: string | null;
  metrics: { name: WebVitalName; value: number }[];
}

/**
 * The reporter's queue for one page load: add() keeps the newest value of each metric id with the route and device at
 * that moment; reports() empties it into one report per route. A metric id already sent is never sent again, so a
 * metric web-vitals reports twice (a CLS after the page came back) is one row, not two.
 */
export function createVitalsQueue(navId: string) {
  const pending = new Map<string, { metric: VitalMetric; route: string; device: DeviceClass }>();
  const sent = new Set<string>();
  return {
    add(metric: VitalMetric, path: string, device: DeviceClass): void {
      if (!(WEB_VITAL_NAMES as readonly string[]).includes(metric.name)) return;
      if (!Number.isFinite(metric.value) || metric.value < 0 || sent.has(metric.id)) return;
      pending.set(metric.id, { metric, route: normalizeRoute(path), device });
    },
    reports(): WebVitalsReport[] {
      const byRoute = new Map<string, WebVitalsReport>();
      for (const [id, { metric, route, device }] of pending) {
        sent.add(id);
        const nav = metric.navigationType && NAV_TYPES.has(metric.navigationType) ? metric.navigationType : null;
        const report = byRoute.get(route) ?? { nav_id: navId, route, device, nav_type: nav, metrics: [] };
        report.metrics.push({ name: metric.name as WebVitalName, value: metric.value });
        byRoute.set(route, report);
      }
      pending.clear();
      return [...byRoute.values()];
    },
    get size(): number {
      return pending.size;
    },
  };
}

/**
 * The body a server route forwards to CIS for one browser report, or null when the browser text is too large or not a
 * report object. Only the report fields pass; the app, the site origin and the commit come from the server route.
 */
export function forwardBody(text: string, server: { app: WebVitalsApp; origin: string; buildSha?: string | null }):
  string | null {
  if (text.length > FORWARD_MAX_BYTES) return null;
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) return null;
  const r = data as Record<string, unknown>;
  const sha = typeof server.buildSha === "string" && /^[0-9a-fA-F]{7,40}$/.test(server.buildSha)
    ? server.buildSha.toLowerCase() : null;
  return JSON.stringify({
    app: server.app, origin: server.origin, build_sha: sha,
    nav_id: r.nav_id, route: r.route, device: r.device, nav_type: r.nav_type ?? null, metrics: r.metrics,
  });
}
