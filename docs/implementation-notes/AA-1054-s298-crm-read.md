# AA-1054 follow-up (S298, lane l3) — the CRM reads the pilot fence over catalog.http.v1 1.6

Root ADR 0006a A15 said "Not yet: the CRM API (A10c) does not read the fence". The CRM holds no grant on any CIS
schema (root ADR 0010 decision 4), so it cannot read `catalog.v_pilot_fence_v1` the way Booking does.

## Decisions

- **HTTP, not a view grant**: `GET /catalog/v1/pilot-fence` on the existing `catalog.http.v1` router (same M2M client
  and scope `cis.catalog/read` the CRM already holds), the `GET /catalog/v1/currencies` precedent (contract 1.5). No
  migration, no new grant: the route reads this process's settings snapshot.
- **Body `{state, cache_s}`**: `state` is `api/core/pilot_fence.state()` verbatim (`on` / `off` / `unknown`), so the
  CRM fails closed on exactly the states CIS itself fails closed on. `cache_s` is the key's own cache window
  (`pilot_fence.cache_seconds()`, the CIS 495 seed's 30 s, edited on Platform › Settings), so the CRM's cache is not a
  new threshold.
- **`settings.ensure_loaded()` before answering**: a fresh task with no snapshot reads the settings once instead of
  answering `unknown` to its first CRM call.

## Changed

- `api/routers/catalog_http.py` (route), `api/schemas/public_api.py` (`CatalogPilotFence`, docs only),
  `api/core/pilot_fence.py` (`cache_seconds()`, docstring), `docs/contracts/catalog.http.v1.openapi.yaml` (byte copy
  of the root 1.6 file), `docs/api/openapi.json` (regenerated with the pinned FastAPI / Pydantic),
  `docs/context/contracts.md`.
- `tests/unit/test_aa976_catalog_http_contract.py`: `getPilotFence` in the served set, every status against the
  contract (off by default, on, unknown, 304, 401, 403), the model pair, the new root sha256.

## Tradeoffs

- The answer carries the usual `Cache-Control: private, max-age=60` of the router; the CRM ignores HTTP caching and
  keeps it for `cache_s`. A route-specific header would differ from the five other reads for no gain.

## Should know

- Ship order: this PR (deploy) before the AA-Partner reader; a CRM that cannot read the route refuses its Dev-only E2E
  staff identities (fail closed), real staff are never affected.
- Same PR, unrelated fix (S297 UI evidence O2, AA-1191): Platform › Settings showed "Allowed —" for a list key with
  allowed values (`cis.billing.enabled_currencies`): `boundsText` now answers "any of USD, VND" (VI "các giá trị
  trong …"), plus the entry range when the key has one.
