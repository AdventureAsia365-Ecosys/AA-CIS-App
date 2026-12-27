# AA-994 follow-up: a late page part keeps the server's language while it hydrates (S325)

## Decisions

- `I18nProvider` hands down the store and `initialLang`, no longer the current language. `useLang()` subscribes to the
  store itself, so every reader uses the server snapshot while it hydrates and switches right after.
- Why: React hydrates a `<Suspense>` boundary after the shell. The language in the context had already switched to
  Vietnamese by then, so the boundary's first text differed from its server HTML: React error 418, and the part was
  thrown away and drawn again. Measured on Dev: AA content and Alerts, 5 of 5 opens in Vietnamese, 0 of 5 in English.
  The new browser test on the old code: 13 of 75 opens fail (Review Queue, Settings, Overview, Compliance, ...); 75 of
  75 pass with the change.
- The public hooks (`useLang`, `useSetLang`, `useT`, `useLocalized`, `useFormat`) keep their signatures.

## Changed

- `frontend/app/_kit/core/useI18n.ts`, `MANIFEST.json`.
- `tests/e2e/admin-routes/admin-routes.spec.ts`: every admin page is opened in Vietnamese too and must raise no error.

## Tradeoffs

- One store subscription per reader instead of one per app. The store is a `Set` of callbacks and changes only when a
  person switches the language.

## Should know

- Text a parent translates and passes as a prop into a `<Suspense>` child can still differ; translate inside the child.
- Kit core: Booking, Partner and TripPlanner get it with the next kit sync.
