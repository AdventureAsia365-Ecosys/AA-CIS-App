# AA-1201 — Web Vitals slice (lane l9-web-vitals, S304): kit reporter, CIS ingest, admin page

Scope 5 of the issue ("Web Vitals: a kit hook sends Web Vitals to an observability page in the CIS admin, 0 USD") and
the done-when "Web Vitals p75 per app shows on a CIS admin page". Lighthouse CI for TripPlanner `/plan` is out of this
slice. The table and settings ship first in the migration-only PR (CIS 522, note `AA-1201-l9-web-vitals-migration.md`);
this PR is the code and needs 522 applied (readiness lists it).

## Decisions

- **Kit core, two files.** `frontend/app/_kit/core/webVitals.ts` (pure, no imports: route normaliser, device class,
  random page view id, the per-page queue, `forwardBody()` for the server routes) and `WebVitalsReporter.tsx` (the
  React part: `useReportWebVitals` from `next/web-vitals`, send on `visibilitychange` hidden and `pagehide` with
  `navigator.sendBeacon`, fetch keepalive as the fallback). Both are in the tokens profile too, so TripPlanner gets them.
- **No browser calls CIS.** Each app has its own server route (CIS admin and Booking `/api/web-vitals`, partner web
  `/web-vitals`, TripPlanner `/api/web-vitals`); it checks the request is from its own site, adds the app id, its site
  origin and its commit (never from the browser) and posts to `POST /content/web-vitals/v1/samples`. No CORS, no secret.
- **The routes always answer 204** (403 only to another site): a refused report must never be a console error, the
  UI smokes count console errors (lessons: "Route BFF chỉ để hiển thị trạng thái phải luôn trả 200").
- **The ingest lives under `/content/`** (`POST /content/web-vitals/v1/samples`): the CIS REST API Gateway has one
  resource per path prefix (AA-CIS-Infra `modules/api_gateway`), and `/content/{content_proxy+}` already forwards public
  routes (photos, tour previews) with authorization NONE and its own throttle; a new `/web-vitals` prefix would need an
  Infra change and a Terraform apply for no gain.
- **Ingest checks, every limit a setting** (`shared/web_vitals_settings.py`): per-minute count per caller address and
  app (Redis window, in-process fallback, the academy verify pattern), body size, shape, metric count, origin host
  allow-list, then the sample. 429 / 413 / 422 / 403 / 202 / 503.
- **Sampling is decided by CIS** from a hash of the random page view id (`sampled()`): the whole page view is kept or
  dropped, and the setting changes at once without a deploy of the four apps. The browser sends every page view (one
  small POST when the page is hidden).
- **Route privacy.** Query and fragment dropped; UUIDs, digit runs, hex ids, long tokens and anything with `@` or `%`
  become `:id`; 12 segments, 200 characters. Same rules in TS and Python, one fixture
  (`tests/fixtures/aa1201_web_vital_routes.json`) tested on both sides.
- **One report per route per flush; a metric id is sent once** (web-vitals may report CLS / INP again after a
  bfcache restore with a new id; the same id twice would count twice in the p75).
- **Admin page** Platform › Web Vitals `/admin/platform/web-vitals` (admin, `ops.read`): one card per app with the five
  p75 tiles, a table per app and UTC day, a table per route (pick one to see its days), the thresholds in force. Range
  1 / 7 / 14 / 30 days, at most the retention window. Kit components only; EN + VI.
- **Retention kind** `retention_web_vital_sample` (30 d, `cis.retention.web_vital_days`, no archive, no rollup, DRY RUN
  first like every retention kind).

## Changed

- The issue said "a kit hook"; it is a component around the Next hook (`WebVitalsReporter`) because the listeners for
  the page-hide flush need an effect, and a component is one line in each root layout.

## Tradeoffs

- Server-side sampling costs one small request per page view even when the view is dropped; the alternative (the browser
  asks for the rate first) costs a request per session and a second source of truth.
- The route of a metric is the path when the metric was reported: an INP / CLS reported at page hide after a client
  navigation counts for the page the user was on then.
- The per-minute limit is per caller address and app; all visitors of one app share it behind its server. One noisy
  visitor can only cost that app some reports in that minute.
- p75 is computed at read time with `percentile_cont` over the window (no rollup table): fine at Dev volume; a daily
  rollup is the step if prod traffic makes the page slow.

## Should know

- Order: CIS 522 migration PR → Infra copy → Migration Apply → this PR → deploy → Kit Sync PRs (Booking, Partner,
  TripPlanner; the bot opens them after this PR merges) → the three app wiring PRs (each needs its Kit Sync in main).
- Tests: `tests/unit/test_aa1201_web_vitals.py` (ingest rules, route, summary, admin route), `frontend/lib/webVitals.test.mjs`
  (kit logic and page helpers), `tests/integration/test_aa1201_web_vitals_sql.py` (insert as cis_app, summary SQL,
  retention DRY RUN then live). Snapshots: route policy, role matrix, openapi.json; lists: retention kinds, capacity.
- The catalogue (root `docs/catalogue/features.yaml`) maps the new page, routers and settings in the root PR of this lane.
