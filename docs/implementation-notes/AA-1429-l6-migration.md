# AA-1429 lane l6 — migration: the A10i address in admin_users_email_chk

S315 lane l6 (Claude Code). The migration-only PR (MIG-4) before the code PR that adds the Dev-only E2E Content Team
identity (root ADR 0006a A10i; design in `AA-1429-l6-e2e-identity.md` of the code PR).

## Decisions

- One contract file (a replaced CHECK on an existing table, no directive line): the 473 rule byte for byte plus one
  branch, the exact address `e2e-cis-content@e2e-mail.lumiguides.it.com` as `content`, no custom role, never an owner
  or the business owner, no password. No row is written: the E2E owner adds the account on Platform › Staff.
- The number is the `NEXT_cis` placeholder (tools/github/mig_number.py numbers it at ship); the integration test finds
  the file by its slug.

## Changed

- `api/migrations/NEXT_cis_aa1429_admin_users_e2e_content_team_email.sql`.
- `tests/integration/test_aa1429_e2e_content_team_email_chk.py` (real Postgres: accepted scope, refused scopes,
  look-alike addresses, 473 branches unchanged, re-runnable, comment).

## Tradeoffs

- None beyond A10i itself: the new CHECK is a superset of the 473 one, every existing row passes.

## Should know

- Applied on Dev by Infra Migration Apply once every job table is idle; then the DB Schema Dump PR shows the new
  definition. The code PR needs no readiness raise (no code path reads the branch).
