# AA-1429 lane l6 — a Dev-only E2E identity with the built-in Content Team role (A10i)

S315 lane l6 (Claude Code). The live Done-when of AA-1429 ("an E2E account with the Content Team role sends a tour
for approval and the owner-role E2E account publishes it") had no identity: e2e-custom-maker holds the custom preset,
e2e-cis-content-lead holds content_lead (which publishes). Root ADR 0006a A10i records the decision.

## Decisions

- **A new identity, not a switched one.** `e2e-cis-content@e2e-mail.lumiguides.it.com`, built-in `content`, groups
  exactly `cis-content`. Rejected options:
  - the A10 address `e2e@` (already `content`): it is the CI Cognito sign-in account, not Dev only, a full session in
    every environment, and its codes land in `inbound/`, which the CI mailbox role reads. Giving it writes would hand
    them to anyone who can run that workflow; making it Dev only would change an older rule other suites rely on;
  - A10f (content_lead): holds `content.publish`, so it proves nothing about the approval rule, and it is the second
    publisher of the AA-1148 walk;
  - A10g (the custom maker): switching it loses the live proof of the custom preset (AA-1393 / AA-1155).
- **Read-only cap with its own allow-list.** Same rules as A10d (Dev only, not an owner, no password, no Booking or
  CRM role) plus a separate two-route list (`E2E_CONTENT_TEAM_WRITES`): save the wording draft (`PUT
  /admin/tours/{tour_id}/draft`) and send it for approval (`POST .../draft/send`). A new identity flag
  `e2e_content_team_writes` opens it; the A10b flag `e2e_allowlisted_writes` and every A10b exception stay A10b only.
  `e2e_staff.allows_e2e_write_route` / `allows_e2e_write_path` give each identity its own list, so the middleware and
  the route policy change by one line each.
- **Stricter binding than A10b**: the flag needs the row AND the token to name the address (ASCII only, exact), role
  `content` and no custom role. A mixed row / token or another group gets the cap without writes.
- **Synthetic tours only, checked in the route.** CIS has no synthetic-tour flag; the rule is the owner walks' rule:
  a hand-made tour (`raw_tours.entry_origin = 'manual'`) whose stored name (`manual_facts ->> 'name'`) starts with
  `SYNTHETIC`. The facts save that could rename a tour stays refused to A10i. Checked before the write transaction,
  403 `e2e_read_only`, logged `tour_draft_e2e_refused`.
- **Publish never reaches the gate for A10i.** Its publish attempt is refused by the cap (403 `e2e_read_only`), not by
  the publish gate. The approval rule itself is proven by the server's own answer to that session
  (`GET /admin/tours/{id}/draft` `publish_refusal = approval_required`, the session hint `approval_required`) and by
  the CI tests of the first AA-1429 PR. Opening publish to a test identity to see the gate's 403 would put a synthetic
  tour one bug away from going live; not worth it.
- **The checks are run by the owner.** A send needs passing checks on the saved text (AA-1407); the checks are a paid
  model call, so they stay off the A10i list. The walk: A10i saves, the E2E owner runs the checks, A10i sends, the
  E2E owner publishes.
- **No readiness raise.** The migration only widens `admin_users_email_chk`; no code path reads it. Only the live
  Staff › Add of the A10i row needs it, which the live steps order after Migration Apply.

## Changed

- `api/core/e2e_staff.py`: A10i constants, `DEV_ONLY_E2E_STAFF_ROLES` entry, `E2E_CONTENT_TEAM_WRITES` (+ paths),
  `SYNTHETIC_TOUR_SQL`, `is_e2e_content_team`, `has_content_team_writes`, `allows_e2e_write_route` / `_path`,
  `is_synthetic_tour`, `synthetic_tour_refusal`.
- `api/core/staff_identity.py`: `StaffIdentity.e2e_content_team_writes` (rule 5e-1).
- `api/core/staff_authz.py`: `StaffPrincipal.e2e_content_team_writes`; `_write_refusal` asks `allows_e2e_write_route`.
- `api/middleware/staff_bearer.py`: asks `allows_e2e_write_path`.
- `api/routers/admin_pipeline/drafts.py`: `_refuse_e2e_tour` before the save and the send.
- `api/services/staff_directory.py`, `services/staff_reconcile.py`: the address, its role, its name, the A10i entry.
- Tests: `tests/unit/test_aa1429_a10i_content_team_e2e.py` (63: constants, look-alikes, identity flags, Dev only,
  middleware, every write route of the route policy x the A10i principal, the route-level synthetic check, directory
  scope, reconcile); three existing tests list the new address / clause.
- Docs: `docs/context/staff-roles.md` (A10i paragraph).

## Tradeoffs

- The synthetic rule is a name prefix: any staff member can name a hand-made tour "SYNTHETIC ...". The worst A10i can
  then do is save a draft or send it for approval on Dev; a person still publishes.
- A10i's codes land in `inbound-admin/` (MFA admin role only), like every Dev-only identity since A10b.

## Should know

- On Dev the walk's `content-publish-refused` 403 is the E2E read-only cap (`e2e_read_only`), which runs before the
  publish approval rule. The live sign of the rule is `publish_refusal = approval_required` on the draft read; the CI
  tests of the first AA-1429 PR cover the rule on a real publish. Evidence and the Done comment must not present the 403
  as the rule.
- Code-health line ratchet: `api/core/staff_authz.py` and `api/services/staff_directory.py` sit at their baselines; a
  new line there needs a line saved elsewhere in the same file.
- Order on Dev: CIS migration applied → this PR deployed → Infra trigger + mailbox apply → the E2E owner adds the row
  on Platform › Staff (role Content Team, no invitation mail needed) → `node tools/uat/owner-walks.cjs` content steps.
- Removal with the A10 family: trigger entry, receipt rule recipient, CHECK branch (a new migration), constants, the
  directory row and the Cognito user.
