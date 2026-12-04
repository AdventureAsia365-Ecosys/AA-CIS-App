# AA-1201 (scope 4) — Accessibility in CI: axe in the UI smoke, a baseline that only shrinks

Slice of AA-1201 (S300 UI/UX audit M15, scope item 4 "axe (Playwright) in each Next.js app's UI smoke"). This repo
holds the shared ratchet in the kit core and the CIS admin part; Booking, the Partner web (Content studio) and
TripPlanner get the same ratchet through the next Kit Sync, then their own smoke PRs.

## Decisions

- **One ratchet, in the kit core**: `frontend/app/_kit/core/axe-gate.mjs` (+ `axe-gate.d.mts` for the TypeScript
  specs), dependency-free Node like `check-kit-copy.mjs`, so the four apps share one key format and one CLI. It is in
  the `tokens` profile too (TripPlanner runs it in its visual run). It imports no axe package (the core's import rule):
  each app's smoke runs `@axe-core/playwright` and hands the result to `writeAxeRecord`.
- **What is gated**: axe with the WCAG 2.0 / 2.1 / 2.2 level A and AA tags (`AXE_TAGS`), findings rated serious or
  critical only (`GATED_IMPACTS`). Best-practice and AAA rules, and minor / moderate findings, are not gated.
- **Key = rule id + page + target selector hash** (as the issue asks). The selector is normalised first so live data
  does not move a key: `:nth-child(7)` -> `:nth-child(n)`, generated ids (React `useId`, Radix, any id with a digit) ->
  `#<id>`, CSS-module hashes blanked, attribute values that carry content (`href`, `src`, `alt`, `title`,
  `aria-label`, `value`, `data-*`) dropped, UUIDs and 3+ digit runs blanked. The hash is the first 16 hex of its
  sha256. The page key is the path the smoke asked for (not the URL it landed on), query sorted, UUIDs -> `:id`,
  numeric segments -> `:n`, plus a variant (`/login [dark]`).
- **The smoke records, a step gates**: `recordAxe()` (tests/e2e/smoke/axe.ts) never throws and never fails a test; it
  writes `tests/e2e/results/smoke/a11y/<page>.json` (rule, impact, normalised selector, hash: no page HTML, no text,
  so it is safe in the staff job's artifact). The step "Accessibility gate (axe)" runs
  `axe-gate.mjs check` against `tests/e2e/smoke/axe-baseline.json` and writes the table to the job summary.
- **No rollback for an accessibility finding**: the gate step has `continue-on-error: true` and exports its outcome
  as the job output `a11y`; `ui-smoke.yml` exports `a11y` (failure when either job's gate failed) and
  `deploy-admin-dev.yml` job `a11y` turns the run red. It is not a need of `rollback` (AA-1119): a finding can come
  from live data, and the previous revision would not remove it. Fix forward.
- **Where CIS runs axe**: every page of the staff smoke's page check (`runPageCheck`, 1440, light: the admin pages
  of `ADMIN_PAGES` the smoke role may open) and `/login` in both colour schemes (the public job, and the staff job's
  public specs), plus the two detail checks (a staff account, a made-up Supply id: their ids become `:id`). Axe runs
  once per page check, before the phone and theme checks resize the page.
- **Seeding**: the baseline holds what could be measured without a session: `/login` and `/login [dark]`, both clean
  (0 findings, measured on the live admin host, S304). A checked page the baseline does not list is "unseeded": the
  gate reports its findings and passes. The staff pages are seeded from the first signed-in run on main
  (`axe-gate.mjs update` on that run's artifact) in a follow-up change; from then on they only shrink.
- **Only shrinks, two places**: (1) post-deploy, a listed page with a finding the baseline does not hold fails the
  gate; `update` prunes fixed entries and seeds new pages but never adds a finding to a listed page. (2) Pull
  request / merge queue, Frontend Lint step "Accessibility baseline only shrinks (axe)": `axe-gate.mjs shrink` of the
  base commit's file against the head's. A page new in the change may seed once (like a lint rule switched on,
  AA-994 S6a); dropping a page is allowed (the smoke stopped opening it). The `frontend` area of the PR path filter
  now includes the baseline file, so a change to it alone still runs the check on the pull request.
- **Pinned install**: root `package.json` pins `@axe-core/playwright` 4.14.1, `axe-core` 4.14.1 and `playwright-core`
  1.64.1 (the root has no lockfile, S270 lesson: an unpinned peer pulled playwright-core 1.65.2 next to 1.64.1). Same
  `npm install` step, same npm registry, no new download step or binary (ci_hygiene WL5 unaffected).

## Changed

- `frontend/app/_kit/core/axe-gate.mjs`, `axe-gate.d.mts` (new); `check-kit-copy.mjs` `TOKENS_PROFILE` lists both;
  `MANIFEST.json` regenerated.
- `frontend/lib/axeGate.test.mjs` (new, 12 tests): page keys, selector normalisation, impact filter, record merge,
  compare / update / shrink, the CLI exit codes, no `import.meta`. Added to both dependency-free kit test lists in
  `ci.yml`.
- `tests/e2e/smoke/axe.ts` (new), `smoke-helpers.ts` (`runPageCheck` records), `ui-smoke.spec.ts` (`/login` both
  schemes), `tests/e2e/smoke/axe-baseline.json` (new).
- `.github/workflows/ui-smoke.yml`: gate step + job output in both jobs, workflow output `a11y`, the records in both
  artifacts. `deploy-admin-dev.yml`: job `a11y`. `ci.yml`: the shrink step, the path filter, the test lists.
- `package.json` (repo root): the three pins.

### Baseline (CIS admin)

| Pages in the baseline | Findings | Pages reported unseeded until the first signed-in run |
|---|---|---|
| 2 (`/login`, `/login [dark]`) | 0 | the admin pages of the staff smoke |

## Tradeoffs

- **Post-deploy gate, not per pull request**: the issue puts axe in the UI smoke, which runs after the deploy on the
  real host. A per-PR run on the stub API (admin route check) would gate before merge but on stub data; it can reuse
  the same ratchet later (one more records folder and baseline).
- **Unseeded pages pass**: the staff pages cannot be measured without the Cognito E2E session, which only CI has.
  Failing them would make the first run red for findings that are years old; seeding from that run keeps the rule
  "only shrinks" honest from then on.
- **Selector normalisation can merge two elements** of one rule into one key (two rows' links). That is the price of
  stable keys on live data; a fix of the element pattern clears every row at once anyway.
- **Light theme only on staff pages**: axe in both themes would double the staff run's axe time (about 50 page
  checks); `/login` runs both. Dark-only contrast on staff pages is covered by the kit's contrast matrix test
  (`tokensContrast`).

## Should know

- Refresh the baseline after a fix: download the smoke artifact (`ui-smoke-<run>` or `ui-smoke-staff-<run>`), then
  `node frontend/app/_kit/core/axe-gate.mjs update --baseline tests/e2e/smoke/axe-baseline.json --results <a11y dir>`.
  `counts` prints the totals for the PR body.
- Local run: `BASE_URL=https://aa-cis.lumiguides.it.com npx playwright test --project=smoke-public -g "colour scheme"`
  then `node frontend/app/_kit/core/axe-gate.mjs check --baseline tests/e2e/smoke/axe-baseline.json --results
  tests/e2e/results/smoke/a11y`. `SMOKE_AXE=0` skips the recording.
- `axe-gate.mjs` uses no `import.meta`: Playwright's CommonJS loader of the CIS and Booking specs loads it too.
- No new threshold or setting: the impact levels and tags are the WCAG conformance target, and the baseline is a
  code-health ratchet like `eslint-suppressions.json`, not a policy value.
- After this merges, the Kit Sync bot opens the sync PRs in Booking, Partner and TripPlanner; their axe PRs need that
  sync merged first (their specs import `axe-gate.mjs` from their kit copy).
