# UI kit pixel baselines

Every state of the UI kit has a committed picture. The kit gallery (the gated `/kit-gallery` route, `KitGallery.tsx`
in `frontend/app/_kit/core`) shows every kit core component in its states. Each gallery entry, and each state that
only shows after a click, is captured at 1440 x 900 in the light and the dark theme and compared with a committed PNG.
A change that moves a picture is red until its author updates the baseline on purpose, so the reviewer sees the visual
change as an image diff in the pull request. This is root ADR 0016 decision 9 ("gallery shots are compared with
committed baselines, small threshold").

## What is compared

| Capture | Source | File |
|---|---|---|
| Every gallery entry (`[data-kit-gallery="<id>"]`, read from the page) | `kit-pixels.spec.ts`, test "every gallery entry" | `entry-<id>-1440-<theme>.png` |
| The opened states: row menu, the three confirm dialogs, the success and error toasts | `STATES` in `kit-pixels.spec.ts` | `state-<id>-1440-<theme>.png` |

All files live in `tests/e2e/visual/kit-baselines/`. A new gallery entry is picked up from the page, so it needs a
baseline the day it lands. A new state that needs a click goes into `STATES`.

The comparison (`PIXELS` in the spec): a pixel counts as changed when its colour moves by more than 0.05 (YIQ distance,
0 to 1), and at most 25 changed pixels pass. Both limits are small on purpose. The render is deterministic inside the
pinned image, and a real token, radius or spacing change moves far more than that.

## Where it runs

- **CI**: `.github/workflows/visual.yml`, job `pr` (the required check
  `Visual (next start, public pages + kit gallery)`), runs on the merge queue and on a manual dispatch of the branch.
  After the frontend build (`KIT_GALLERY=1`), the step "Kit pixel baselines" runs
  `tests/e2e/visual/kit-pixels.sh --no-build`. CI never writes a baseline (`--update-snapshots=none`).
  - A mismatch, a missing baseline or a stale baseline (a PNG with no entry or state) is red.
  - A self-test runs in the same command: a planted radius change on the buttons entry must fail the comparison. If it
    passes, the run is red, because the comparison would be broken.
  - On a failure the expected, actual and diff PNGs upload as the artifact `kit-pixels-diff-<run id>` (14 days).
- **Locally**: the same script. It renders inside the Docker image `mcr.microsoft.com/playwright:v<pin>-noble`, where
  `<pin>` is the exact `@playwright/test` version in the root `package.json`. The fonts, Chromium and anti-aliasing are
  the same on a laptop and on the runner, so a local update gives the same PNGs as CI.

## Commands

From the repository root. You need Docker, `npm install` at the root and `npm ci` in `frontend/`.

```bash
npm run kit:pixels            # check: build with the gallery on, compare, write nothing
npm run kit:pixels:update     # update: write the changed and missing baselines, delete the stale ones
tests/e2e/visual/kit-pixels.sh --no-build            # check against the current frontend/.next build
tests/e2e/visual/kit-pixels.sh --update --no-build   # update against the current build
```

A plain `npx playwright test` never compares or writes these baselines: the spec skips itself unless the script runs
it (`KIT_PIXELS=1`).

## Changing a picture on purpose

1. Make the kit change in `frontend/app/_kit/core` (the canonical copy; root ADR 0016).
2. Run `npm run kit:pixels:update`. The script lists the PNGs it wrote or deleted.
3. Open the changed PNGs and check that they show exactly the change you meant, in both themes.
4. Commit the PNGs in the same pull request as the code change.
5. The reviewer reads the image diff on GitHub (the "Files changed" tab shows PNGs side by side, as swipe or
   onion skin) and approves the pictures together with the code.

Never update the baselines to make an unexplained red run green. Find out first why the picture moved.

## Bring a token change in as reviewed diffs

A token refresh (colours, radius, spacing, type scale) changes many pictures at once. Make the token change in its
own pull request, run the update, and commit every changed PNG. The pull request then shows the whole visual refresh,
entry by entry, light and dark, for review.

## Limits

- Desktop width only (1440). The 390 width and the overflow rules stay in the visual captures (`visual.spec.ts`),
  which assert layout rather than pixels.
- Data pages are never pixel-compared: Dev data changes. Only the gallery's fixed demo data is.
- The kit copies in Booking, AA-Partner and TripPlanner are byte-identical to this core (kit sync), so these
  baselines cover them. An app's own pages are not covered here.
- Upgrading the Playwright pin changes the image and can move anti-aliasing. Upgrade the pin, run the update, and
  commit the new PNGs in the same pull request.
