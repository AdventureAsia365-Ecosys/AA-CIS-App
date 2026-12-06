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
- **Key = rule id + page + a hash of the element's structural path** (review fix, S304; baseline version 2). The
  first build hashed axe's `node.target`, as the issue words it. The independent review showed why that is not stable on
  live pages: axe builds `target` from the classes, attributes and tags that are least common in the whole document,
  so the same element gets a selector of another *shape* when the number of cards or rows or their labels change (the
  first TripPlanner baseline held one card link under three shapes: `a[href]`, `a[aria-label]`,
  `.aspect-\[4\/5\].tp-lift[href]`); no normalisation of values can hide a shape change. Now every smoke runs axe with
  `axeRunOptions()` (the WCAG tags + `ancestry: true`) and the key hashes `node.ancestry`, a pure tag path
  (`html > body > div:nth-child(2) > main > a:nth-child(5)`), with every `:nth-child(k)` dropped (axe writes it only
  when the parent has more than one child, so even its presence follows the data). The normalised `target` stays in
  the record and the baseline as a readable label (`selector`). A node without an ancestry (axe run without the option
  reports `:root`) falls back to the normalised target. The hash is the first 16 hex of the sha256. A version 1
  baseline is refused with "delete the file and run `update`" (its keys mean something else). The page key is the
  path the smoke asked for (not the URL it landed on), query sorted, UUIDs -> `:id`,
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
- **Seeding and `--strict`** (review fix, S304): `check --strict` also fails on a page the baseline does not list
  when that page has a finding, so no page the smoke opens stays outside the ratchet. The public job runs `--strict`
  now (its pages, `/login` and `/login [dark]`, are seeded: 0 findings, measured on the live admin host, S304, again
  with the ancestry keys). The staff job cannot be seeded before merge (the Cognito E2E session exists only in CI on
  main), so it runs without `--strict` for exactly one deploy: the first Deploy Admin Dev run after the merge uploads
  `ui-smoke-staff-<run id>` with every signed-in page's record; a seed change then runs `axe-gate.mjs update` on it,
  commits the baseline and adds `--strict` to the staff job's gate step in the same change. This is an ordered step
  of the slice (the orchestrator's live steps), not a later follow-up; AA-1201 scope 4 is not Done before it.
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
- `frontend/lib/axeGate.test.mjs` (new, 16 tests): page keys, selector normalisation, ancestry paths (one key for the
  three target shapes of one element), run options, impact filter, record merge, compare / `--strict` / update /
  shrink, version 1 refused, the CLI exit codes, no `import.meta`. Added to both dependency-free kit test lists in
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

S306 seed (the ordered step above): the baseline was updated from the staff job artifact `ui-smoke-staff` of Deploy
Admin Dev run 47503298868 (main, 05/12), and the same keys checked clean (`check --strict`: 0 new, 0 fixed, 0
unseeded) against the artifact of an earlier run on main (47487073381), so the structural keys are stable between
runs. The staff job's gate step now runs `--strict`.

| Pages in the baseline | Clean pages | Findings | Per rule |
|---|---|---|---|
| 12 (`/login` x 2 + the 10 admin pages the smoke role opens) | 2 | 55 | label-content-name-mismatch 49, select-name 4, color-contrast 1, label 1 |

The 53 staff findings are now frozen; fixing them (mostly icon buttons whose `aria-label` does not contain their
visible text, and two selects without a name) prunes the baseline with `update`.

## Tradeoffs

- **Post-deploy gate, not per pull request**: the issue puts axe in the UI smoke, which runs after the deploy on the
  real host. A per-PR run on the stub API (admin route check) would gate before merge but on stub data; it can reuse
  the same ratchet later (one more records folder and baseline).
- **Unseeded pages pass**: the staff pages cannot be measured without the Cognito E2E session, which only CI has.
  Failing them would make the first run red for findings that are years old; seeding from that run keeps the rule
  "only shrinks" honest from then on.
- **The structural path merges elements** that share a tag path (every card link of one grid, two sections built
  alike) into one key per rule. That is the price of keys that do not move with live data; a fix of the element
  pattern clears them all at once, and a new finding at another place in the markup is another key. A markup refactor
  (a wrapper added) changes the paths of the elements below it: their old entries show as fixed and the new ones as
  new. The shrink check refuses a new key on a listed page, so a refactor of markup that still carries a known
  finding fixes that finding in the same change (the expected way), or the post-deploy gate goes red on it.
- **Count per (page, rule) was the other option** (the review's second suggestion): it survives refactors, but one
  fixed finding would hide one new finding of the same rule on the page. Structural paths keep findings apart.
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
- Merge order: this change -> the Kit Sync PRs it triggers in Booking, Partner and TripPlanner -> their axe PRs
  (their specs import `axe-gate.mjs` from their kit copy; Partner and TripPlanner CI now refuse a smoke import of a
  kit core file their copy does not have, Booking's frontend type-check covers `e2e/**`) -> the CIS staff seed change
  (and the Partner studio seed change) after the first signed-in run on main.
