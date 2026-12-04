// AA-1201 (S304) — the pure part of the kit Web Vitals reporter (app/_kit/core/webVitals.ts) and the CIS page helpers
// (lib/webVitals.ts). The route fixture is the one the CIS ingest test reads (tests/fixtures/aa1201_web_vital_routes.json),
// so the browser and the ingest normalise a path the same way.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import {
  FORWARD_MAX_BYTES, createVitalsQueue, deviceClass, forwardBody, newNavId, normalizeRoute,
} from "../app/_kit/core/webVitals.ts";
import { fmtVital, ratingTone, vitalsQuery } from "./webVitals.ts";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROUTES = JSON.parse(readFileSync(join(HERE, "..", "..", "tests", "fixtures", "aa1201_web_vital_routes.json"),
  "utf8")).cases;

test("normalizeRoute matches the CIS ingest on every fixture case", () => {
  for (const [path, route] of ROUTES) assert.equal(normalizeRoute(path), route, path);
  assert.equal(normalizeRoute(null), "/");
});

test("deviceClass follows the kit layout steps", () => {
  assert.deepEqual([320, 767, 768, 1023, 1024, 1440].map(deviceClass),
    ["mobile", "mobile", "tablet", "tablet", "desktop", "desktop"]);
});

test("newNavId is 32 hex characters from the random source", () => {
  assert.equal(newNavId((b) => b.fill(171)), "ab".repeat(16));
  assert.match(newNavId(), /^[0-9a-f]{32}$/);
});

test("the queue sends one report per route, only the five metrics, and never a metric id twice", () => {
  const q = createVitalsQueue("zznav0001");
  q.add({ name: "LCP", value: 1800, id: "m1", navigationType: "navigate" }, "/admin/tenants/123", "desktop");
  q.add({ name: "TTFB", value: 300, id: "m2", navigationType: "navigate" }, "/admin/tenants/456", "desktop");
  q.add({ name: "CLS", value: 0.01, id: "m3", navigationType: "soft" }, "/admin/zz", "mobile");
  q.add({ name: "Next.js-hydration", value: 5, id: "m4" }, "/admin/zz", "desktop");
  q.add({ name: "INP", value: -1, id: "m5" }, "/admin/zz", "desktop");
  q.add({ name: "LCP", value: 1900, id: "m1", navigationType: "navigate" }, "/admin/tenants/123", "desktop");
  assert.equal(q.size, 3);
  const reports = q.reports();
  assert.deepEqual(reports, [
    { nav_id: "zznav0001", route: "/admin/tenants/:id", device: "desktop", nav_type: "navigate",
      metrics: [{ name: "LCP", value: 1900 }, { name: "TTFB", value: 300 }] },
    { nav_id: "zznav0001", route: "/admin/zz", device: "mobile", nav_type: null, metrics: [{ name: "CLS", value: 0.01 }] },
  ]);
  assert.equal(q.size, 0);
  q.add({ name: "LCP", value: 2500, id: "m1" }, "/admin/zz", "desktop");
  assert.equal(q.size, 0);
  assert.deepEqual(q.reports(), []);
});

test("forwardBody keeps only the report fields and takes app, origin and commit from the server", () => {
  const browser = JSON.stringify({ nav_id: "zznav0001", route: "/x", device: "desktop", nav_type: "navigate",
    metrics: [{ name: "LCP", value: 1 }], app: "booking", origin: "https://zz.test", build_sha: "ffffffff", extra: 1 });
  const out = JSON.parse(forwardBody(browser, { app: "cis", origin: "https://aa-cis.zz.test", buildSha: "ABCDEF12" }));
  assert.deepEqual(out, { app: "cis", origin: "https://aa-cis.zz.test", build_sha: "abcdef12", nav_id: "zznav0001",
    route: "/x", device: "desktop", nav_type: "navigate", metrics: [{ name: "LCP", value: 1 }] });
  assert.equal(JSON.parse(forwardBody("{}", { app: "crm", origin: "o", buildSha: "unknown" })).build_sha, null);
  assert.equal(forwardBody("not json", { app: "cis", origin: "o" }), null);
  assert.equal(forwardBody("[1]", { app: "cis", origin: "o" }), null);
  assert.equal(forwardBody("x".repeat(FORWARD_MAX_BYTES + 1), { app: "cis", origin: "o" }), null);
});

test("page helpers: tone per rating, value format and query", () => {
  assert.deepEqual(["good", "needs_improvement", "poor", "few"].map(ratingTone),
    ["success", "warning", "danger", "neutral"]);
  assert.equal(fmtVital("LCP", 2512.4), "2.51 s");
  assert.equal(fmtVital("INP", 180), "180 ms");
  assert.equal(fmtVital("CLS", 0.0812), "0.081");
  assert.equal(fmtVital("TTFB", null), "—");
  assert.equal(vitalsQuery({ days: 7, app: null, route: null }), "days=7");
  assert.equal(vitalsQuery({ days: 14, app: "crm", route: "/bff/zz" }), "days=14&app=crm&route=%2Fbff%2Fzz");
});
