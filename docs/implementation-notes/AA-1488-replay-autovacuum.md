# AA-1488: no autovacuum in the integration test database

## Decisions
- Autovacuum is off on the throwaway test clusters only: the CI service, the nightly run and the local pre-push cluster.
- It is a server setting, not a retry of the failed migration: a retry would hide a real deadlock between migrations.

## Changed
- `ci.yml` and `nightly-integration.yml`: the "Setup test DB user" step runs `ALTER SYSTEM SET autovacuum = off` and reloads.
- `scripts/pre-push.sh`: the local cluster starts with `autovacuum=off`.

## Tradeoffs
- Planner statistics stay empty unless a test runs ANALYZE. The replayed tables are small.

## Should know
- Seen on PR 2065, shard 4/4: `243_x1_owner_role_grants.sql` deadlocked with `autovacuum: ANALYZE shared.schema_versions`.
- A cluster given through `CIS_TEST_DB_PORT` keeps its own setting.
