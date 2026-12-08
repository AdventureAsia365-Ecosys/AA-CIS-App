# AA-1367 (S308) — CIS 528, the migration-only PR

MIG-4 order: this PR (CIS 528 + the compiled settings defaults + the module that names the keys) → copy to
AA-CIS-Infra and DB Migrate apply → the AA-1367 code PR (which raises readiness to 528). Full notes: `AA-1367.md`.

## Decisions
- **Contract class** (no `-- migrate: expand` line): config rows and a backfill UPDATE, like CIS 525 / 505.
- **Eleven nullable columns on `shared.place_photo`** (no new table): the sheet facts are 1:1 with a synced photo, and
  the photo read views already read that table. CHECKs bound the texts (300 / 200 characters), the order (1-999) and
  the enums (`tour_match_rule` sku / name, `photo_kind` country_cover / tour_cover / body, `licence` aa_owned /
  reuse_allowed / no_reuse).
- **Backfill `tour_match_rule = 'name'`** on every automatic tour match: before 528 the name match was the only rule.
- **Partial unique indexes**: one tour cover per tour and one country cover per country, rejected rows excluded. No row
  holds a `photo_kind` before the file, so the build cannot fail.
- **Four settings** with EN + VI guides: name fallback (bool, true), rows per sheet (1000), narrowest cover (1600 px),
  narrowest in-article photo (1000 px). `services/photos/policy.py` names them (settings lint).

## Should know
- Number 528 was assigned by the orchestrator; 527 belongs to another lane. Migration preflight refuses a number other
  than main max + 1, so 527 must be on main first (or the PR carries `migration:out-of-order`).
- Behaviour on apply: none for running code (nothing on main reads or writes the columns; no value rows).
- Checked locally on a rolled-back transaction: the DDL part applies twice (idempotent) and the code's new SQL runs
  against it. The settings part runs in CI's replay (the local test database has no settings tables).
