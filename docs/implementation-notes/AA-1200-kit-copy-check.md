# AA-1200 — kit copy check (`check-kit-copy.mjs --copy-text`)

Part of AA-1200 (S300 UI/UX audit Q10). The job-principal part of AA-1200 has its own notes file (`AA-1200.md`) in
the CIS branch that changes the jobs.

## Decisions
- A new mode `--copy-text <dir> [--ignore <path>]...` in the canonical kit script, so every consumer gets it through
  the normal kit sync (no per-repo script).
- Message files are `*messages.ts` and `i18n*.ts` (all naming styles found in CIS, Booking, Partner, TripPlanner).
  In them, a string literal fails when it holds a sentence join (`\p{Ll}\.\p{Lu}`, only in strings with a space, so
  dotted keys such as `duty.region.VN` pass) or a UUID.
- `.tsx` files: a JSX expression that ends a sentence (`{t("….")}`) followed by a line break and an inline `{…}` fails,
  because JSX drops that line break ("…later date.B2B rule…" on the Booking agency tiers page). A `{" "}` or a next
  element that is a block (block tag, or className with block / flex / grid / table) passes.

## Changed
- Wired into CIS `ci.yml` (both kit self-check steps) and `scripts/pre-push.sh` (`frontend_kit`).
- Consumers (Booking, Partner) wire it in their own AA-1200 branches after the kit sync lands.

## Tradeoffs
- Static text check only: it cannot see an id filled into a placeholder at runtime (that is fixed in the page code).
- The JSX rule is a heuristic (a block element with a custom class that is not block / flex / grid is still flagged);
  the fix is one `{" "}`.

## Should know
- Run on all four frontends on 2026-12-01: CIS, Partner, TripPlanner clean; Booking had 2 real glue bugs (agency
  tiers banner, settings deposit help), fixed in the Booking AA-1200 branch.
- MANIFEST.json regenerated (`node scripts/kit-manifest.mjs`). After merge the Kit Sync bot opens the consumer sync PRs.
