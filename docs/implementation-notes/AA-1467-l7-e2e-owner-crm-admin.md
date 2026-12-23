# AA-1467 (lane l7, S320): the Dev-only E2E owner with crm-platform-admin

The decisions, changes, tradeoffs and things to know of this lane are in
[`AA-1176-e2e-owner.md`](AA-1176-e2e-owner.md), section "S320 follow-up: the crm-platform-admin set" (the E2E owner's
own note, so the whole A10h story stays in one place).

## Decisions
- Accept exactly two group sets for the E2E owner on Dev (root ADR 0006a A10h and A10h-2); refuse every other set.

## Changed
- See the linked section.

## Tradeoffs
- See the linked section.

## Should know
- Ship before the AA-CIS-Infra trigger and the identity tool add `crm-platform-admin` to the account.
