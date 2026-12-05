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
  app (Redis window, in-process fallback, the academy verify pattern), then a per-minute count over all callers
  together (`cis.web_vitals.ingest_global_per_minute`, review fix: the public route is reachable by anyone, so a flood
  from many addresses must not fill the table), body size, shape, metric count, origin host allow-list, then the
  sample. 429 / 413 / 422 / 403 / 202 / 503.
- **Sampling is decided by CIS** from a hash of the random page view id (`sampled()`): the whole page view is kept or
  dropped, and the setting changes at once without a deploy of the four apps. The browser sends every page view (one
  small POST when the page is hidden). Review fix: the setting's label, description and guide now say it decides what
  CIS **stores**, not what is sent (option (a) of the review; making the apps drop out-of-sample reports would need a
  public read of the share in four server routes for little gain at Dev volume).
- **Route privacy.** Query and fragment dropped; UUIDs, digit runs, hex ids, long tokens and anything with `@` or `%`
  become `:id`; 12 segments, 200 characters. Review fix: a base64url token can have no digit (about 3 % of 22-character
  codes), so a 16+ character segment with an upper-case letter or `_` is a token too (app slugs are lower-case kebab),
  and the segment after a capability prefix (`/verify/`, `/trip/`, `/c/<kind>/`, `/preview/tours/`) is always `:id`.
  Same rules in TS and Python, one fixture (`tests/fixtures/aa1201_web_vital_routes.json`) tested on both sides.
- **One row per page-view metric, its final value (review fix).** web-vitals (reportAllChanges off) reports CLS and
  INP again with the SAME metric id at every page hide after the value grew. The first version sent an id once, so a
  staff admin that switched tabs early stored a too-small CLS / INP. Now the reporter resends the newest value of each
  id at every hide and the ingest upserts on `metric_key` (CIS 522: a one-way hash of app, page view id, metric name
  and metric id, UNIQUE; `cis_app` has UPDATE on `value`, `received_at` only). The browser sends the metric id;
  a report without one is 422 `bad_metric_id`.
- **The landing route (review fix).** The first metric fixes the page load's route, device and navigation type; all
  five metrics of a page load count for that route (as CrUX does). INP and CLS cover the whole page load, including
  later client-side navigation; the page's route section says so. One report per hide, not one per route.
- **Admin page** Platform › Web Vitals `/admin/platform/web-vitals` (admin, `ops.read`): one card per app with the five
  p75 tiles, a table per app and UTC day, a table per route (pick one to see its days), the thresholds in force. Range
  choices 1 / 7 / 14 / 30 days up to the retention window plus the window itself (`window.max_days` of the answer,
  review fix); the API reads a longer `days` as the window instead of 422, so a stale link never fails. The route
  table lists at most `cis.web_vitals.max_routes_shown` routes (busiest first, the page says "N of M"), and the read
  runs in a read-only transaction under a 10 s statement timeout (503 when it is cut). Kit components only; EN + VI.
- **Retention kind** `retention_web_vital_sample` (30 d, `cis.retention.web_vital_days`, no archive, no rollup, DRY RUN
  first like every retention kind).

## Changed

- The issue said "a kit hook"; it is a component around the Next hook (`WebVitalsReporter`) because the listeners for
  the page-hide flush need an effect, and a component is one line in each root layout.

## Tradeoffs

- Server-side sampling costs one small request per page view even when the view is dropped; the alternative (the browser
  asks for the rate first) costs a request per session and a second source of truth.
- Landing route vs last route: the landing route keeps the five metrics of a page load together and matches CrUX;
  an INP caused on a later in-app page is charged to the landing route. Storing both was weighed and left out (one
  more column and a second population on the page for little use at Dev volume).
- Upsert vs holding CLS / INP until `pagehide`: `pagehide` is unreliable on mobile, so the value is resent at every
  hide and replaced in place.
- The per-minute limit is per caller address and app; all visitors of one app share it behind its server. One noisy
  visitor can only cost that app some reports in that minute.
- p75 is computed at read time with `percentile_cont` over the window (no rollup table): fine at Dev volume; a daily
  rollup is the step if prod traffic makes the page slow.

## Should know

- Review fixes (S304) change CIS 522 (still in review): `metric_key` column + UNIQUE, column UPDATE grant, two new
  settings (`ingest_global_per_minute`, `max_routes_shown`), the `sample_pct` text. The migration PR and this PR carry
  the same `shared/web_vitals_settings.py` and `compiled_defaults.json`.

- Order: CIS 522 migration PR → Infra copy → Migration Apply → this PR → deploy → Kit Sync PRs (Booking, Partner,
  TripPlanner; the bot opens them after this PR merges) → the three app wiring PRs (each needs its Kit Sync in main).
- Tests: `tests/unit/test_aa1201_web_vitals.py` (ingest rules, route, summary, admin route), `frontend/lib/webVitals.test.mjs`
  (kit logic and page helpers), `tests/integration/test_aa1201_web_vitals_sql.py` (insert as cis_app, summary SQL,
  retention DRY RUN then live). Snapshots: route policy, role matrix, openapi.json; lists: retention kinds, capacity.
- The catalogue (root `docs/catalogue/features.yaml`) maps the new page, routers and settings in the root PR of this lane.
