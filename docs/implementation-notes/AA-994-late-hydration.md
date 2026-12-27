# AA-994 follow-up: a late page part keeps the server's language while it hydrates (S325)

## Decisions

- **Why.** React hydrates a `<Suspense>` boundary after the shell. A language, or a translated text, handed down through
  a context has already switched to Vietnamese by then, so the part's first text differs from its server HTML: React
  error 418, and the part is thrown away and drawn again. On Dev: AA content and Alerts, 5 of 5 opens in Vietnamese,
  0 of 5 in English; against the stub API 13 of the 75 admin page addresses.
- **`I18nProvider` hands down the store**, no longer the current language. `useLang()` subscribes to the store itself, so
  every reader uses the server snapshot while it hydrates and switches right after.
- **`PageIaProvider` also takes a function `(lang) => PageIa`** and the admin shell passes one: the page's title is named
  by the reader, in the reader's language. With the first change alone AA content, Place cards and Supply copy still
  failed, because their titles arrived already translated (found by the independent review). A plain value works as before.
- **One `storage` listener per language store.** Every reader is a subscriber now; one listener per reader would call
  every reader once per reader when another tab switches the language (measured by the review: 4 s at 1000 readers).
- The public hooks (`useLang`, `useSetLang`, `useT`, `useLocalized`, `useFormat`, `usePageIa`) keep their signatures.

## Changed

- Kit core: `useI18n.ts`, `i18n.ts`, `PageHeaderParts.tsx`, `primitives.tsx` (type export), `MANIFEST.json`.
- `frontend/app/_kit/AdminShell.tsx`, `adminNav.tsx` (`navLabelIn`).
- Tests: `tests/e2e/admin-routes/admin-routes.spec.ts` opens every admin page in Vietnamese and allows no uncaught error;
  it first waits for the Vietnamese nav (proof that the page hydrated) and for an idle browser. A fixed 500 ms wait
  passed on a busy machine while three pages were still broken. `i18n.test.mjs`, `kitNavPatterns.test.mjs`.

## Tradeoffs

- One subscription per reader instead of one per app: mounting 1000 readers takes 43 ms instead of 8 (review's figure).

## Should know

- Text that a parent translates and passes as a prop into a `<Suspense>` child can still differ; translate in the child.
- Booking and Partner get the kit files with the next kit sync; TripPlanner uses the `tokens` profile and gets only
  `i18n.ts`. Booking passes `initialLang` from the cookie, so it never had the error.
