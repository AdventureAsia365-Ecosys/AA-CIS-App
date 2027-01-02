# AA-1390: the CIS relay, Booking on Today and in the Apps list

Root ADR 0025 decision 6, PR 4 of AA-1390 (S330). The serve side and its tabs are in `AA-1390.md`, with the settings of
this relay (CIS 591). Code of this note: `api/services/workqueue_peers.py`, `api/routers/admin_today.py`,
`frontend/lib/peerRows.ts`.

## Decisions

- **The twin of Booking's relay.** Same states, limits, cache rules and words, so both directions fail alike.
- **The person's own verified token.** Taken from the scope state of the staff bearer middleware, not through
  `platform_apps.relay_authorization`, which falls back to a raw header. Only the `cis-admin` client is relayed.
- **Every staff role may call the route.** It returns only what Booking counts for that person; Booking checks the role.
- **Sentry adds no trace header to outgoing calls** (`trace_propagation_targets=[]`): the relay sends a fixed header set.
- **Today asks after the CIS summary answered**, so a slow Booking never holds the CIS rows back.
- **The sidebar never asks.** It is on every page; it repeats the answer Today has in this tab. No number before Today
  was opened, "–" when the answer is stale, failed or incomplete, no number at all without Booking access.
- **The writer's empty own queue no longer says "All clear"**, which would speak for Booking too; it says that nothing is
  assigned to the person.
- **The settings reader is in both PRs, byte for byte.** `api/services/workqueue_relay_settings.py` ships with CIS 591
  (the settings lint wants a reader next to the seed), and this branch does not stack on that one, so it carries the same
  file: the app imports and its tests run before 591 merges, and identical adds merge without a conflict. Change the file
  in both branches or in neither until 591 has merged.

## Changed

- Route `GET /admin/today/peers` (`staff_authz.py`, route snapshots, `docs/api/openapi.json`); the relay client closes in
  the lifespan.
- `frontend`: `lib/peerRows.ts`, `app/_kit/useTodayPeers.ts`, `app/admin/today/peers.messages.ts`, the Today page, the
  Apps list of `app/_kit/Sidebar.tsx`.
- Tests: `tests/unit/test_aa1390_peers.py`, `frontend/lib/peerRows.test.mjs`,
  `tests/e2e/admin-routes/today-peers.spec.ts`.

## Tradeoffs

- The cache is per API task: two tasks can ask Booking twice in a minute for one person, and may be up to 60 s apart.
- The queue list of `frontend/lib/peerRows.ts` repeats the registry (paths and "counts toward the total"); a test keeps
  the two in step.
- On a phone, Booking's late rows can push lower bands down; the measured shift of the fixture is 0.04.

## Should know

- Merge only after CIS 591 is applied on Dev. Without the keys the relay answers `disabled` and Today shows CIS alone.
- The CRM joins when its registry block has keys: the reader, `BOOKING_QUEUES` and the sidebar each need that app then
  (`lib/peerRows.test.mjs` fails as a reminder).
- Outside dev / test / local the relay stays off until root ADR 0025 Phase B.
- After the live check (01/01/2027): the admin proxy forwarded only Content-Type, so the browser never saw the route's
  `no-store`. `frontend/lib/upstreamHeaders.ts` now keeps an upstream `no-store` and still drops any other Cache-Control.
