# AA-1201 — Web Vitals slice, migration PR (CIS 522)

Lane l9-web-vitals of S304. The code (ingest, admin page, kit reporter, retention kind) ships in the next CIS PR and
keeps its own note, `AA-1201-l9-web-vitals.md`. This PR is migration-only (MIG-4, class contract).

## Decisions

- One table `acp_shared.web_vital_sample`, one row per metric value of a page view (not one row per page view with five
  columns): INP and CLS arrive late or update, and p75 per metric is one `percentile_cont` over one column.
- `acp_shared`, not `shared`: only the CIS admin reads it (DM-1.5, the CIS 475 precedent for ops tables).
- App ids `cis`, `booking`, `crm`, `tripplanner`: the same ids as `acp_shared.ops_sample.app`; the partner web reports
  as `crm`.
- No user id, session id, IP address, user agent or query string. The route is stored with id-like segments replaced
  by `:id` (done in the browser and again in the ingest). The random page view id decides the sample and is never
  stored as such.
- **One row per metric of a page view, upserted (review fix, S304).** web-vitals reports CLS and INP again with the
  same metric id each time the page is hidden after the value grew. `metric_key` (32 hex, UNIQUE) is a one-way hash the
  ingest makes of the page view id and the browser's metric id; the ingest does `ON CONFLICT (metric_key) DO UPDATE`,
  so the table holds the latest (final) value, not the first one. `cis_app` gets UPDATE on `value` and `received_at`
  only (column grant).
- No rating column: the good / poor thresholds are settings and may change, so the page computes the colour at read
  time.
- 19 settings, all enforced from this PR on (17 first, plus `ingest_global_per_minute` and `max_routes_shown` from
  the review: a cap on reports from all callers together and on the routes the page lists, so a flood from many
  addresses cannot fill the table or make the page unbounded): `shared/web_vitals_settings.py` names every key (the settings-lint reader
  check), the same pattern as CIS 475 and `shared/ops_status_thresholds.py`. The defaults are the web.dev thresholds.
  The sample share starts at 100 % because Dev has little traffic.
- Allowed site hosts are a list setting (`lumiguides.it.com` and its sub-domains), so a new production domain is an
  admin change, not a deploy.
- Retention window `cis.retention.web_vital_days` (30 days, maker-checker like the other retention windows).

## Changed

- Review fix (S304): `cis.web_vitals.sample_pct` now says what it does: it decides which page views CIS **stores**;
  the browsers still send every report and the server routes forward it (label, description and EN + VI guide).

- Nothing against the issue: the Web Vitals scope 5 asked for a kit hook and a CIS page. The table and settings are the
  storage it needs.

## Tradeoffs

- `double precision` for the value: CLS is a small fraction and the rest are milliseconds; no money, so no numeric.
- The value cap (600,000 ms) refuses absurd values instead of storing outliers that skew p75.

## Should know

- Number 522 = CIS main max (521) + 1 on 04/12/2026. Renumber points are listed in the migration header.
- The root PR of this lane adds the DM-7.1 retention row; it must merge before the Infra copy (Retention rows check).
- Tests: `tests/unit/test_aa1201_web_vitals_settings.py`, `tests/integration/test_aa1201_migration_522.py`.
