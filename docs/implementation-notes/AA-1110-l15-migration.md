# AA-1110 — migration of the Dev-only E2E business owner (A10j, S326)

## Decisions

- `admin_users_email_chk` gains one branch: `e2e-business-owner@e2e-mail.lumiguides.it.com` as `admin`, no custom role,
  never an owner, never the business-owner marker, no password. The 554 branches are kept byte for byte.
- A contract file (a replaced CHECK on an existing table), so it ships alone. No row is written.

## Changed

- `api/migrations/*_aa1110_admin_users_e2e_business_owner_email.sql`.
- `tests/integration/test_aa1110_e2e_business_owner_email_chk.py`.

## Tradeoffs

- A CHECK cannot see the environment. "Dev only" is held by the code and the WORKFORCE trigger.

## Should know

- The code PR does not need this file to deploy. The row can be added on Platform > Staff only after the apply.
- The unique index of the business owner and `shared.v_staff_booking_grant` are untouched.
