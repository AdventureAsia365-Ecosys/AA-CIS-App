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
| The opened states (`data-kit-gallery-state="<id>"` in the gallery) | `STATES` in `kit-pixels.spec.ts` | `state-<id>-1440-<theme>.png` |

The opened states today:

| State | What it shows |
|---|---|
| `rowmenu-open` | The row menu, open |
| `confirm-plain`, `confirm-reason`, `confirm-busy-error` | The three confirm dialogs (plain, with a required reason, busy with an error) |
| `confirm-await` | The awaited `useConfirm()` dialog |
| `toast-success`, `toast-error`, `toast-undo` | The three toast looks: success, error with Retry, undoable with Undo |
| `drawer-open` | The Drawer the table opens on a row click |
| `infotip-open` | The info bubble next to a KPI label |
| `needs-retried` | NeedsYouNow after Retry on the failed source |
| `tabs-more-open` | Tabs v2: the "More" list of the track strip, open, first item focused |
| `propose-open` | The ProposeDrawer opened from "Propose a change" |
| `settings-invalid` | The settings page after a Save with an empty name: the error at its field, the footer |
| `pending-withdraw` | The PendingBand's Withdraw confirm |
| `palette-open` | The command palette with the results of two sources, the first row marked |
| `shortcuts-open` | The list of keyboard shortcuts with the single-key switch |
| `side-nav-rail` | The SideNav as the icon rail, after Collapse |
| `account-menu-open` | The account menu of the kit top bar: the name, the actions, and what stands under them |
| `phone-account-menu-open` | The same menu on a phone that has the language and theme switches in it |
| `density-compact` | The table density demo after Compact: one table follows, one keeps its own padding |

All files live in `tests/e2e/visual/kit-baselines/`. A new gallery entry is picked up from the page, so it needs a
baseline the day it lands. A state that needs a click works the same way: the control (or region) that opens it
carries `data-kit-gallery-state="<id>"`, and the test "every gallery state has a baseline" is red until the same id is
in `STATES` (with how to open it and what to capture). A marker with no `STATES` row, or a row with no marker, is red.

The comparison (`PIXELS` in the spec): a pixel counts as changed when its colour moves by more than 0.02 (YIQ distance,
0 to 1), and at most 25 changed pixels pass. Both limits are small on purpose. The render is deterministic inside the
pinned image, so the pixel count only absorbs stray anti-aliasing. At 0.02 a grey moved by about 6 RGB steps (a quiet
border or surface token edit) is caught; 0.05 would let about 13 steps through.

## Where it runs

- **CI**: `.github/workflows/visual.yml`, job `pr` (the required check
  `Visual (next start, public pages + kit gallery)`), runs on the merge queue and on a manual dispatch of the branch.
  After the frontend build (`KIT_GALLERY=1`), the step "Kit pixel baselines" runs
  `tests/e2e/visual/kit-pixels.sh --no-build`. CI never writes a baseline (`--update-snapshots=none`).
  - A mismatch, a missing baseline or a stale baseline (a PNG with no entry or state) is red.
  - Two self-tests run in the same command (Playwright project `kit-pixels-selftest`): a planted radius change on the
    buttons entry and a planted 6-step shift of the line grey on the table entry must each be reported as changed
    pixels. If either passes, or fails for another reason (a timeout, a missing entry), the run is red.
  - On a failure the expected, actual and diff PNGs upload as the artifact `kit-pixels-diff-<run id>` (14 days). The
    self-tests' planted diffs land in `tests/e2e/results/kit-pixels-selftest/` and are not uploaded, so the artifact
    only shows real changes.
  - The step is skipped on a cancelled run (a dequeued merge group), so no Playwright image is pulled for nothing.
  - The step is part of a required check from its first merge. Root ADR 0016 decision 9 records why (the bullet added
    2026-12-08) and the fallback if it proves flaky.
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

The build is independent of the machine. The script moves `frontend/.env.local`, `.env.production.local` and
`.env.development.local` aside for the build (and puts them back), and unsets every `NEXT_PUBLIC_*` variable of the
shell, so a local update renders the same gallery as CI. Keep the gallery itself free of environment values: it must
not read `process.env` or a `NEXT_PUBLIC_*` setting, or a baseline would depend on where it was made.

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
  baselines cover their components in the CIS theme only. Each app's own brand theme (`brandTheme.ts`) and an
  agency's runtime theme are not pixel-compared, nor are an app's own pages.
- Upgrading the Playwright pin changes the image and can move anti-aliasing. Upgrade the pin, run the update, and
  commit the new PNGs in the same pull request.
