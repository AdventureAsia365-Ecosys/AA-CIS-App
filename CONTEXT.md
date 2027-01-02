---
id: ARCH-06-cis
title: "AA-CIS-App — Repo Context"
description: Stack, boundaries, ownership, domain terms and working rules of AA-CIS-App (API incl. the Content studio API, job worker, admin app); read it before designing or changing code in this repo.
type: explanation
status: active
owner: nghiep
audience: [engineer, agent]
applies_to: [aa-cis-api, aa-cis-worker, aa-cis-frontend]
last_reviewed: 2026-11-01
review_every_days: 90
related: [ARCH-01, ARCH-05, ARCH-08, docs/adr/README.md]
---

# AA-CIS-App — Repo Context

The core application of the Adventure Asia (AA) ecosystem: the **CIS (Content Intelligence
System)** backend + admin/tenant frontends. It is where a tour becomes shared master content and
where a marketplace tenant turns that content into channel-specific published content. This is the
B2B/admin side of the ecosystem — distinct from AA-TripPlanner-Web (the B2C consumer trip
planner) and AA-CIS-Infra (the Terraform that provisions the AWS resources this app runs on).

> This file is the short entry point: what the repo is, how to run it, its boundaries and the map of the
> [detail pages](#detail-pages) under `docs/context/` (split on 24/11/2026, AA-1118). The detail pages hold the
> repo context (stack, gateway, jobs, deploy, roles, tenancy) and the domain glossary of the Master Content →
> Tenant Content pipeline (AA-539/540); keep each page in sync with the code it describes.

## What it is (role in the AA ecosystem)

- **Product surface**: two audiences in one app — **Admin** (AA staff running master content and
  cross-tenant oversight, the A-series) and **Tenant** (marketplace tenants publishing their own
  channel content, the T-series).
- **Position**: the hub product. It **owns** the master content pool and the whole content
  pipeline; TripPlanner reads the shared `shared.destinations` reference data but never drives
  this pipeline. AA-CIS-Infra provisions the cloud resources this app runs on but contains no app
  logic.
- **Ownership split**: this repo owns its application code and its DB schemas/migrations
  (`acp_*`, `*_aa_internal`, `acp_shared.*`, `acp_contract.*`, and since CIS 420 `learn`, the AA Academy
  learner records of root ADR 0022). AWS resources (VPC/RDS/ECS/ALB/
  API GW/Lambda/OIDC) are owned by **AA-CIS-Infra** — "App owns code, Infra owns resources."
  Owner per schema and per `shared.*` table (CIS also owns `shared.destinations` since ADR 0002):
  `AA-Ecosys/docs/database/schema-ownership.md`. A migration here is applied to Dev from its
  identical copy in `AA-CIS-Infra/db/migrations/cis/` by the **DB Migrate** workflow, before the
  code that needs it merges.

- **Currency**: USD only (tech lead S295, AA-1191). Which currencies the platform shows and accepts is the setting
  `cis.billing.enabled_currencies` (default USD only; USD always enabled); Booking and the partner CRM read it from
  CIS. Rule and readers: [tenancy](docs/context/tenancy.md), "Currency rule: USD only".
- **Plan fees at launch**: no plan price list applies at launch (business owner 02/12/2026, AA-1370). The setting
  `cis.billing.plan_fees_mode` (default `reference_only`) makes every non-internal tenant free while the list stays a
  reference price; `charge` bills the list again. AI budgets never depend on it. Rule and readers:
  [tenancy](docs/context/tenancy.md), "Launch pricing: plan fees at zero".

## Run it locally

The shortest path that works without AWS access. The [README](README.md) has the full commands and the variable
names; the Dev environment is described under [Deploy & CI](docs/context/deploy-ci.md).

| Part | Command (from the repo root) | Needs |
|---|---|---|
| Python setup | `python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt` | Python 3.12 |
| Unit tests | `ENVIRONMENT=test DATABASE_URL=postgresql://x/y JWT_SECRET=x .venv/bin/python -m pytest tests/unit/ -q` | nothing else: no database, no AWS |
| Lint | `.venv/bin/python -m flake8 .` (line length 120) | |
| Integration tests | `scripts/pre-push.sh --integration` runs the integration tests your diff touches on a throwaway PostgreSQL cluster it starts itself | PostgreSQL 15 or 16 binaries; by hand, a throwaway database whose user is a superuser, as in CI (the test setup applies every `api/migrations/` file) |
| API | `.venv/bin/python -m uvicorn api.main:app --reload --port 8000`, then `curl -s localhost:8000/health` | a reachable PostgreSQL in `DATABASE_URL` (the API opens its pool at start and refuses to start without one) and a local `JWT_SECRET` |
| Job worker | `.venv/bin/python -m worker` (a separate process) | the same database |
| Admin app | `cd frontend && npm ci && npm run dev` (port 3000) | Node 20 or later; the API base comes from its server environment (README, "Environment variables", Frontend row) |
| Pre-push checks | `scripts/install-hooks.sh` once per clone; each push then runs `scripts/pre-push.sh` | |

- Copy `.env.example` to `.env` and ask the tech lead for values; never point a local run at the Dev database.
- Run frontend installs in a worktree, not in the main checkout of the workspace.
- Leave the paid-provider keys (LLM, DataForSEO) empty locally: a local run must not spend money.

## Detail pages

This file is the short entry point (S282 audit R19: it had grown past 5,800 lines). The detail moved, unchanged,
to [`docs/context/`](docs/context/); read the page of the area you change before designing or changing code there.

| Page | What it holds |
|---|---|
| [Architecture at a glance](docs/context/architecture.md) | The backend and frontend stack, the repo layout and the runtime services |
| [AI gateway and model routing](docs/context/ai-gateway.md) | The gateway, connections, routes, budgets, reliability, data class per stage and the Jev decision layer |
| [Cost observability, cost guard and the job runner](docs/context/cost-and-jobs.md) | The cost ledger and views, the spend guard and the durable job runner with its kinds |
| [Batch lanes, plans, billing and tenant runtime](docs/context/runtime-features.md) | Bedrock and gateway batch lanes, plans and quota, billing, tenant account pages and live writing progress |
| [Schemas, photos, places, infra limits and settings](docs/context/data-places-settings.md) | Owned schemas, retired tables, photos, the place pipeline, infra limits and the settings registry |
| [Deploy and CI](docs/context/deploy-ci.md) | Workflows, required checks, deploy, migrations on Dev and the guards |
| [Contracts with other apps](docs/context/contracts.md) | The views, HTTP APIs and events CIS publishes or reads |
| [Staff roles and permissions](docs/context/staff-roles.md) | Staff roles and permissions, administrator MFA, the admin navigation, the audit trail, cost per app, the alerts catalogue and the retired Booking staff token |
| [Content role charter](docs/context/content-role-charter.md) | The content staff member's preset (Content + B2B desk), jobs, pages, what she may change and what waits for the business owner |
| [Tenant control plane, lifecycle and DB role](docs/context/tenancy.md) | Tenants, plans and entitlements, lifecycle and the tenant DB role |
| [Content pipeline domain language](docs/context/domain-language.md) | The glossary of master, platform-derived and tenant content, model operations and Jev decisions |
| [Writing memory](docs/context/writing-memory.md) | Governed writing memory: rules, examples, gates (platform and tenant) |
| [Pipeline stages](docs/context/pipeline-stages.md) | The A-series and both T-series, stage by stage |
| [Tour data lineage and the tour sync check](docs/context/tour-sync.md) | What is made from a tour's text, how a change reaches it, the check that proves it, and why a rerun wave cannot close while data lags |
| [Ownership, frequency and cross-tenant mechanisms](docs/context/ownership.md) | Who owns each content object, how often it is computed and every cross-tenant mechanism |
| [UI kit Today patterns](docs/context/kit-today-patterns.md) | The kit NeedsYouNow list (bands, queue rows, sources and the all-clear rule, fixed-height skeleton) and KpiTile v2 (link, delta, target, sparkline, not enough data) |
| [UI kit navigation and notice patterns](docs/context/kit-nav-patterns.md) | Tabs v2 (URL param, "More" overflow, link variant), Callout, PageHeader v2 (title from the IA, `back`, one product name) and PageNotFound |
| [UI kit command palette and shortcuts](docs/context/kit-command-palette.md) | The kit CommandPalette (pages, sources, page actions), the shortcut registry of the ShellFrame, the `?` list with the single-key switch, and the rule that no key takes a decision |
| [UI kit app shell](docs/context/kit-app-shell.md) | The kit AppShell from one config: the SideNav, the top bar with the account menu, the phone bottom bar, their props and rules, and what the shell of each app still draws itself |
| [UI kit table density](docs/context/kit-density.md) | The comfortable / compact choice of a person: the store and its before-paint script, the `--aa-density-*` variables, the switch, and when a table keeps its own padding |
| [UI kit record patterns](docs/context/kit-record-patterns.md) | RecordLayout (facts, tabs, side; one column with folded facts on a phone; `wideTab`), FactList and Fact, the KitLink looks (inline, back, external) and CenteredCard |
| [UI kit legal page](docs/context/kit-legal-document.md) | LegalDocument: the one layout of a legal page (head, draft notice, "In brief", contents, 720 px text, the AI cards), who uses it and how it reaches each app |
| [UI kit list patterns](docs/context/kit-list-patterns.md) | The kit FilterBar (URL state, segments, the phone "Filters (n)" sheet, neutral Clear filters), FilterChips, and the DataTable no-match state, groups, phone card fields by priority, light chrome and caption |
| [UI kit RoleGate and typed fields](docs/context/kit-role-gate-and-typed-fields.md) | The kit RoleGate (one "only <role> can …" state, readable-not-changeable and not-readable, display only: the API stays the authority), the DateField read-back and the CountrySelect |
| [UI kit propose and approve](docs/context/kit-propose-approve.md) | The kit ProposeDrawer and PendingBand: one maker-checker style (propose with a reason and who approves, the waiting band with Withdraw / Approve / Reject behind a confirm; display only, the API decides) |
| [UI kit form hook and settings page](docs/context/kit-form-settings.md) | The kit useKitForm (errors on blur, focus on the first error, server errors at their field, the unsaved-changes guard) and SettingsPage / SettingsSection (one width, one Save in a sticky footer) |
| [UI kit tokens source](docs/context/kit-tokens-source.md) | Where an `--aa-*` value is defined (`frontend/design-tokens`, DTCG JSON), the tiers, and how `npm run kit:tokens` writes it into the kit's `tokens.css` and the Figma variables files |
| [UI kit pixel baselines](docs/context/kit-pixel-baselines.md) | The committed pixel baselines of the kit gallery (every entry and opened state, 1440, light and dark): how CI compares them, how to update them on purpose, how to review the image diff |
| [UI kit visual refresh v2](docs/context/kit-visual-refresh.md) | The direction A+ look of every staff and agency app: role tokens (surfaces, elevation, input border, status roles), the shell canvas and sidebar, the header band, the status chip, the KPI tile and the Vietnamese font fallback |

## Boundaries — what this repo does NOT do

- It does not provision AWS resources or OIDC roles (that is AA-CIS-Infra).
- It does not run the B2C map trip planner (that is AA-TripPlanner-Web).
- **Only CIS writes content** (root ADR 0002, 01/10/2026): tours, atoms, places
  (`shared.destinations`), itinerary places / tour graph, photos. Other apps read views and write
  only their own schema (+ `shared.llm_call_log` telemetry); the `tripplanner` DB role is read-only on
  `shared.destinations` (migration 201). The place pipeline (extraction, geocoding, tour graph) still
  lives in the TripPlanner, frozen until it moves to CIS (AA-712).
- TripPlanner reads CIS content through the `catalog.*` views, with one HTTP exception: the draft of a hand-made tour,
  by a short-lived signed preview link (`GET /content/tour-previews/{token}`, contract `catalog.tour.preview` v1,
  AA-1181 b; `services/content_workspace/preview.py`). The token is signed with a sub-key of the existing
  CIS↔TripPlanner purge secret; nothing is stored.

---

# Content Pipeline Domain

The Master Content → Tenant Content glossary and the stage-by-stage pipeline now live in
[domain language](docs/context/domain-language.md), [writing memory](docs/context/writing-memory.md),
[pipeline stages](docs/context/pipeline-stages.md) and [ownership](docs/context/ownership.md).

## Open questions

1. ~~Segment/Route/Score scope contradicts this issue's own boundary statement.~~ **Closed by
   AA-545 (migration 146, 06/09/2026)**: Segment/Score/Route/Hub are platform-wide. The
   per-tenant period and the reasoning are kept in `docs/adr/0001-*.md` (Atom/Segment),
   `0002-*.md` (Search Demand shared) and `0003-*.md` (decision to go platform-wide).
2. **T5/T6 labels are now historical/dead** (see [pipeline stages](docs/context/pipeline-stages.md)) — any UI epic spec that
   still refers to "T5" or "T6" as a tenant-facing stage should be corrected to "A3 atomize" /
   "admin atom curation" respectively before build starts.

## Related documents

- `docs/investigation/aa-social-media-audit.md` — the field-by-field comparison against Ms.
  Thư's origin repo (Segment/Route/Slate/Subject/Piece) this glossary's Tenant-side definitions
  are grounded in.
- `docs/adr/0001-atoms-platform-wide-segments-per-tenant.md` — the ADR for Open Question 1's
  Atom/Segment half; also records why the Segment/Score/Route/Hub per-tenant default exists.
- `docs/adr/0002-search-demand-shared-across-tenants.md` — the ADR for Open Question 1's Search
  Demand half (AA-540).
- `docs/adr/0003-segment-score-route-hub-will-become-platform-wide.md` — the decision (AA-542)
  that Segment/Score/Route/Hub per-tenant was tech debt; carried out by AA-545.
- `docs/adr/0004-live-writing-progress-via-redis-poll.md` — live writing progress (AA-637).
- `docs/adr/0010-governed-writing-memory.md` — governed writing memory: release-gated rules and
  pinned examples, no fine-tuning; supersedes the AA-132 lessons loop (AA-915).
- `docs/implementation-notes/AA-526.md`, `AA-527.md`, `AA-529.md`, `AA-540.md` — build records
  for the A3 atomize move, the admin atom-curation page, Facts Entry, and this table
  respectively.
