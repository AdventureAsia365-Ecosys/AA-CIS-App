# AA-1176 — Dev-only E2E owner (root ADR 0006a A10h), AA-CIS-App part

Tech lead decision S288: the orchestrating agent gets "an admin like me" for live checks only an owner can run. One new
WORKFORCE address, `e2e-owner@e2e-mail.lumiguides.it.com`, Dev only, groups exactly `cis-admin` + `booking-admin`.

## Decisions
- **Not read-only, own flag.** The address is NOT in `e2e_staff.DEV_ONLY_E2E_STAFF_ROLES` (that map means "read-only
  cap"). The identity carries a new flag `e2e_owner`; `e2e_read_only` stays False and `is_owner` is the row's. Every
  existing A10b exception keys on `e2e_allowlisted_writes` and none of them fires for it.
- **Exact shape or 403.** `resolve_staff` routes a row or token whose e-mail lower-cases to the address into
  `_check_e2e_owner`: outside `ENVIRONMENT == "dev"` → 403 `e2e_not_allowed_here`; otherwise 403 `e2e_owner_scope`
  unless row AND token are both exactly the ASCII address, the token's groups are exactly `{cis-admin, booking-admin}`,
  the resolved role is `admin` (not custom) and the row is `admin` without a custom role. A row/token mix with any
  other address, a look-alike, or a wider/narrower group set is refused, never capped.
- **MFA exemption.** `staff_mfa.is_admin_session` returns False for `e2e_owner`. Reason: the e-mail code lands in the
  mailbox prefix `inbound-admin/`, which only the MFA admin IAM role can read; that read is the second factor.
- **D5 limits (Staff page).** As actor it never changes an owner, the business owner or its own row (roles, disable,
  enable, sign-out, sync, resend invite: 403 `e2e_owner_scope`); never sets or clears the business-owner marker; never
  counts as "another active owner" (`SQL_OTHER_ACTIVE_OWNERS` excludes it), so the last real owner stays protected. It
  may create staff and change non-owner staff (the invite of `info@adventure.asia` as Content is one of the live steps).
  `_require_owner` now returns the actor row (with `email`) and refuses the E2E owner actor outside Dev.
- **Erasure approval.** `e2e_tenant_writes.refuse_any_e2e` (erasure approve / new round: "only a person approves an
  erasure", A10b-5) refuses the E2E owner too (403 `e2e_owner_scope`).
- **Directory scope.** `_E2E_TEST_STAFF_ROLES[owner] = "admin"`, `DEV_ONLY_E2E_BOOKING_ROLES[owner] = "admin"`, and the
  Dev-only environment set is `DEV_ONLY_E2E_ADDRESSES` (read-only set + owner). So the Staff page may create / sync it
  on Dev only, with exactly CIS admin, Booking admin (or none), no CRM role. `is_e2e_test_email` is True for it, so
  `staff_custom_roles._may_hold_marker` refuses it as business owner.
- **Owner marker data path.** No product route sets `is_owner`; the marker comes from the AA-CIS-Infra master run-script
  `db/scripts/aa1176_e2e_owner_row.py` (DB Migrate `mode=run-script`, dry run first). A migration seed was rejected:
  it would put an owner row on every future environment.
- **Test learner / tenant assignment.** `learn.py` marks it `is_test` (refused outside Dev) and the tenant assignment
  route keeps it on synthetic tenants, via the new `e2e_staff.is_dev_only_e2e_address`.
- **Readiness** requires 473: without it the CHECK refuses the row the Staff page would write.

## Changed
- `api/core/e2e_staff.py`: A10h constants, `is_e2e_owner` (ASCII raw value, exact), `is_e2e_owner_like`,
  `is_dev_only_e2e_address`, `DEV_ONLY_E2E_ADDRESSES`, `E2E_OWNER_SCOPE`.
- `api/core/staff_identity.py`: `StaffIdentity.e2e_owner`, rule 5f, `_check_e2e_owner`.
- `api/core/staff_mfa.py`, `api/middleware/staff_bearer.py` (log field `e2e_owner`), `api/core/e2e_tenant_writes.py`.
- `api/services/staff_e2e_owner.py` (new: the D5 limits, kept out of `staff_directory.py`, which the code-health
  file-size baseline does not let grow), `api/services/staff_directory.py` (scope, environment, calls into it),
  `api/services/staff_custom_roles.py` (marker refusal).
- `api/routers/learn.py`, `api/routers/admin_tenant360.py` (Dev-only address helper).
- `services/staff_reconcile.py`: known E2E entry A10h.
- `api/core/readiness.py`: 473.
- Tests: `tests/unit/test_aa1176_e2e_owner.py`; pinned lists in `test_aa1091_e2e_cs_pricing_preset.py`,
  `test_aa816_staff_reconcile.py`. Migration test in `tests/integration/test_aa1176_migration_473.py` (migration PR).
- Spec `tests/e2e/admin-evidence/owner-live.spec.ts` (agent-only, `E2EOWNER=1`), `tests/e2e/helpers/mailbox.ts`.

## Tradeoffs
- The MFA exemption on an owner-level identity is the real widening. It rests on: Dev only in four layers (trigger
  flag + Terraform precondition, CIS, Booking, CRM), the code readable only by the MFA admin role, exact groups.
- D5 is stricter than the tech lead asked ("an admin like me"); it removes the worst outcome (the agent demoting or
  disabling the tech lead) at no cost to the live steps.
- The weekly security report's owner count still counts the E2E owner: `STAFF_SQL` is pinned to read no e-mail column
  (test_aa1003_r4p2_reports), and the reconcile already lists it as a known E2E identity.
- Maker-checker (D6): the account can technically be the checker of a real person's proposal (settings registry,
  Booking price / policy versions). Kept as an operating rule in the ADR (maker yes, checker no); a code guard is a
  follow-up if the tech lead wants one.

## Should know
- Sign in to CIS FIRST: the first sign-in links the Cognito sub, and Booking reads the owner marker only for linked
  rows (`shared.v_staff_booking_grant`).
- Live order: CIS 473 applied → this PR + Booking + Partner deployed → Infra trigger/recipient applied → Cognito user
  (tool) → run-script dry run, flip, run → `owner-live.spec.ts`.
- Removal: a real owner disables the row on Platform › Staff at any time (allowed; D5 never blocks a real owner). This
  is the only immediate removal: Disable also disables the Cognito user and signs it out, and Booking and the CRM trust
  the token's groups, so a database-only change (the Infra run-script's REMOVE mode, which refuses an active row) is
  cleanup after Disable, never instead of it (review finding, S288). Full
  removal with the A10 family (AA-1054): constants, guards, MFA exemption, spec, reconcile entry, the row (DRY RUN) and
  the Cognito user, a new migration restoring the 462 CHECK.

## S320 follow-up: the crm-platform-admin set (Refs AA-1467, root ADR 0006a A10h-2)

### Decisions
- Tech lead decision S320: on Dev the E2E owner may also hold WORKFORCE `crm-platform-admin`, so the agent can run the
  pilot onboarding runbook's CRM steps (create agency, first-owner invite) on a synthetic agency. CIS accepts exactly
  two sets (`e2e_staff.E2E_OWNER_GROUP_SETS`): the A10h set and the A10h-2 set (the same plus `crm-platform-admin`).
  Any other set (another CRM group, a fourth group, a partial set) stays 403 `e2e_owner_scope`; Dev only as before.
- CIS maps nothing from `crm-platform-admin` (no CIS role, capability or route reads it; the CRM console relays and the
  CRM decides), so the resolved identity is the same with either set (test pins equal capabilities).
- Staff reconcile: the known E2E entry lists the A10h-2 set as `other_groups`, and a known E2E identity's CRM role is
  read from its allowed set (the trigger map and the Infra tool give it, never a directory grant), so the owner with
  the A10h-2 set is "known", not `crm_role` drift. Another CRM group on it is still drift.
- CIS in front of the CRM (orchestrator choice T3): the CRM holds the E2E owner's agency create and first-owner invite
  to synthetic agencies, but on Dev a NEW pilot's CRM agency is created synthetic and is marked real only at the CRM's
  next entitlement pull. So every CIS route that creates a CRM agency or invites its first owner refuses the E2E owner
  unless the CIS tenant is synthetic (`is_canary` and not the pilot; 403 `e2e_synthetic_only`, before any CRM call):
  Platform > Agencies create and owner-invite relays, `POST /admin/tenants/{id}/crm-onboarding`, and the provisioning
  routes' inline CRM onboarding (reported as `crm_onboarding` skipped, `http_status` 403, code `e2e_synthetic_only`;
  the provisioning itself is committed). `api/core/e2e_tenant_writes.e2e_owner_real_crm_tenant`. Every other caller
  is unchanged and costs no DB read; the other relayed writes are left to the CRM (it refuses the E2E owner there).

### Changed
- `api/core/e2e_staff.py` (`E2E_OWNER_CRM_ADMIN_GROUPS`, `E2E_OWNER_GROUP_SETS`, `E2E_SYNTHETIC_ONLY`),
  `api/core/staff_identity.py` (`_check_e2e_owner` reads the sets), `services/staff_reconcile.py` (known entry + CRM
  role of a known E2E identity), `api/core/e2e_tenant_writes.py` (the CRM agency write check),
  `api/routers/admin_crm_console.py` and `api/routers/admin_tenant_provision.py` (its four call sites).
- `tests/unit/test_aa1467_e2e_owner_crm_writes.py` (the four call sites, synthetic vs real, no DB read for others).
- Tests: `tests/unit/test_aa1176_e2e_owner.py` (both sets resolve, other sets refused, outside Dev refused, the set on
  the A10b address refused, reconcile known / drift), `test_aa1091_e2e_cs_pricing_preset.py` (pinned `other_groups`),
  `test_aa1054_pilot_fence.py` (the fence also refuses the A10h-2 set).

### Tradeoffs
- The CIS check covers the CIS paths; a direct CRM call with an id CIS has not onboarded yet is covered only by the
  CRM's own synthetic marker (the CRM cannot read the CIS pilot marker today: `catalog.v_tenant_account_v1` is granted
  to Booking only). Follow-up if needed: grant that view to the CRM role and read `is_pilot` there.
- The Staff page "Sync" of the E2E owner row would remove `crm-platform-admin` (the directory holds no CRM grant for an
  E2E address, by design). Re-run the AA-CIS-Infra `crm_dev_identity.py --env dev e2e-owner --apply` after such a Sync.

### Should know
- Order: this PR, the Booking and Partner PRs deployed first, then the Infra trigger (A10h-2 extra set) and the tool;
  adding the group before the apps accept it locks the account out of all three.
