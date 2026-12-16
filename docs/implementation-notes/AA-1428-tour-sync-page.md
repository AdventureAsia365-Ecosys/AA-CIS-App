# AA-1428 — Tour sync on Data coverage and on Today (S314)

The page side of the tour sync check (`AA-1428-tour-sync-check.md`, `docs/context/tour-sync.md`). No API change.

## Decisions

- **A section of Data coverage, not a page of its own.** The question is the same ("is the data complete and in step"),
  the reader is the same (the tech lead), and Platform keeps its short menu.
- **Today shows one counted Do row, only to the tech lead.** It counts the failing checks of the newest run that proves
  something. When no run has proved anything for two days (a setting), the row says that instead, as one thing to look at:
  a check that stopped running must not look like a check that passed.
- **What did not run is named.** A skipped or timed-out check is listed apart from the passed ones.

## Changed

- `frontend/app/admin/data-coverage/TourSync.tsx`, `tourSync.messages.ts`, `page.tsx`; `lib/tourSync.ts` (the rules, with
  node tests); the Today row (`lib/openItems.ts`, `lib/myWork.ts`, `today/`); `lib/rbac.ts`.
- `tests/e2e/admin-routes/tour-sync.spec.ts`: 1440 and 390 px, English and Vietnamese, axe, on a stub API.

## Tradeoffs

- The waves closed with a reason are listed here because the admin has no page for waves.

## Should know

- The section reads one call (`GET /admin/tour-sync`); it is not part of the Data coverage call and fails on its own.
