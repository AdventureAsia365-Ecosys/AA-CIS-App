# AA-1110 — the Dev-only E2E business owner (A10j, S326)

The tech lead chose "make a permanent test account" on 28/12/2026, so that the add / lock right of A16 can be exercised
live. Design record: root ADR 0006a A10j. The right itself: `AA-1110.md`.

## Decisions

- **The marker stays with the one real person.** The unique index, `shared.v_staff_booking_grant` and AA-Booking are
  untouched. `staff_delegate.may_act` accepts the test address in place of the marker, so the same limits code runs.
- **A flag of its own, `e2e_add_lock`**, set only when the row and the token both have exactly the A10j shape on Dev.
  Any other shape that names the address is refused 403 `e2e_business_owner_scope`, not merely capped.
- **Read-only apart from the five add / lock routes.** No A10b exception, no `docs.owner_read`, no view-as.
- **It cannot touch a real person.** The extra limits run on the locked rows before any write, Cognito call or audit row.
- **Synthetic means name AND address** (`SYNTHETIC…` and `synthetic-…@adventure.asia`). The brief asked for the name only.
  The name is free text that the caller of an add types, so the name alone would have let the account create a Cognito
  user for a real colleague who is not in the directory yet.
- **The limits are code, not settings**, as for the other E2E identities. `cis.staff.delegate_roles` applies unchanged.
- **The invite route is on the allow-list and refused by the writer**, so its refusal carries the account's own code.

## Changed

- `api/core/e2e_staff.py`, `staff_identity.py` (rule 5e-2), `staff_authz.py`; `api/middleware/staff_bearer.py` (comment).
- `api/services/staff_e2e_business_owner.py` (new), `staff_delegate.py`, `staff_directory.py`;
  `services/staff_reconcile.py`; `api/routers/admin_platform.py` (`viewer.can_add_lock`).
- Staff page: `useAddLock` follows the API's `can_add_lock` for an E2E session.
- Tests: `test_aa1110_a10j_e2e_business_owner.py`; the lists in the A10d, A10e-2 and reconcile tests.
- Migration (its own PR): `admin_users_email_chk` with one more branch, and its Postgres test.

## Tradeoffs

- The migration is a contract file (a replaced CHECK), so it is a separate PR. No code path needs it before the row is
  added on the Staff page.
- `GET /admin/session` still says `read_only` / `e2e` for this account, so other pages offer it no write.
- The page shows it the controls on every account, as for the real business owner. The API refuses the real people.

## Should know

- The CIS cap covers CIS only. AA-Partner must recognise the address first (its `cis-admin` token reaches
  `/crm/ops/v1` without CIS), so the Infra trigger holds the address behind its own switch (root ADR 0006a A10j).
- Live order: migration applied, code deployed, Infra trigger and mailbox recipient applied, the AA-Partner change live,
  the Infra switch `identity_e2e_business_owner_enabled` turned on, then the E2E owner adds the row on
  Platform › Staff (role Admin, no invitation). Until then nobody can sign in with the address.
- After it locks `e2e-cis-admin@`, only a platform owner or the E2E owner can bring that account back.
