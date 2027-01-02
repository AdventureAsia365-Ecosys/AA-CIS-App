# UI kit: CommandPalette and keyboard shortcuts

One command palette (Ctrl K / ⌘K) and one list of keyboard shortcuts (`?`) for the staff and agency apps. The canonical
code is in `frontend/app/_kit/core` of this repo; Booking and AA-Partner get byte-identical copies through the kit sync
(root ADR 0016). See both in the kit gallery (admin Platform > UI kit), entry **Command palette and list of shortcuts**.

**Status:** the CIS admin (below) and the Booking staff admin use it. The CRM and the Content studio still open their own
palettes until their adoption change; until then they import the names below from the `core/` files, because an app's barrel
exports them in the change that deletes its local palette. `?` and its list already work in every ShellFrame.

## Register inside the shell

`ShellFrame` holds what the page offers and the one `keydown` listener. Two hooks add to it, for as long as the component
is on the page:

```tsx
usePaletteActions(mayPlan ? [{ id: "new-trip", label: t("newTrip"), run: () => setOpen(true) }] : []);
useShortcuts(busy ? [] : [{ id: "next", keys: "j", label: t("next"), group: t("review"), run: next }]);
```

- **Call them in a component rendered inside the frame.** `AdminShell`, `CrmShell` and `PortalShell` render the
  `ShellFrame`, so their own body is outside it: a hook there silently does nothing.
- **The app filters.** Core knows no role. Leave out what the person may not do, and pass an empty list while the page is
  busy. The API stays the authority.
- An `embedded` ShellFrame (the gallery's) keeps its own lists and listens to no key.

## Shortcuts (`core/shortcuts.ts`, `core/useShortcuts.tsx`)

| Field | What it does |
|---|---|
| `keys` | One key as the browser names it (`"j"`, `"["`, `"?"`), or `"Mod+K"`: Ctrl, ⌘ on a Mac. Letters match in either case. |
| `label`, `group` | The line and the heading in the `?` list, in the page's language. |
| `inDialog` | A ref to an element inside a dialog: the shortcut runs while that dialog is the top one. Without it no shortcut runs under any dialog. `"any"` runs under every dialog, and `run` decides. |
| `allowInFields` | Also while typing. Counts only with `Mod+`. |

A key does nothing in a text field, with Alt, while an input method composes, or when something else has handled it. On a
clash the last one registered runs, and only that one is listed. `?` and `Mod+K` belong to the shell.

**A key never takes a decision.** In a review, `A` moves the focus to the approve control and `R` to the reject control;
Enter then does what a click does. If the control is off, focus the field that unlocks it. If the person has no such
control, do not register the key.

The `?` list (`core/ShortcutHelp.tsx`, opened by `useShell()?.openShortcuts()`) shows what is registered now and the switch
**Single-key shortcuts** (WCAG 2.1.4). It is on by default and kept in the browser (`core/singleKeyStore.ts`). Off stops
every key without Ctrl or ⌘, `?` too; Ctrl K and its action "Keyboard shortcuts" still work.

## CommandPalette (`core/CommandPalette.tsx`, `core/commandPalette.ts`)

```tsx
<ShellFrame palette={(c) => (
  <CommandPalette open={c.paletteOpen} onClose={c.closePalette} pages={pages} sources={sources}
    minChars={MIN_CHARS} debounceMs={DEBOUNCE_MS} words={{ placeholder, label }}
    onNavigate={(row) => (row.external ? window.location.assign(row.href) : router.push(row.href))} />
)} … />
```

| Prop | What it does |
|---|---|
| `pages` | The rows of the menu the person sees. `keywords` holds other names, such as the one in the other language. |
| `sources` | `{ id, title, search(term, signal) }`, answering `{ rows, notice? }` or `{ refusal }`. A source with one request for several kinds sets `group` on each row. |
| `minChars`, `debounceMs` | Required, without a kit default: when the sources are asked. Pages and actions match from the first letter. |
| `onNavigate` | Opens a row that has an `href`. A row with `run` runs it instead. |
| `testIds` | `dialog`, `input`, `row` (text, or a function of the row), `status`, `refusal`, `notice`. |

- **Order:** actions, pages, then the sources as given. An empty box shows the actions and the pages.
- **Rows of earlier words are never shown**, so Enter cannot open one. The older request is aborted.
- **A source that fails or refuses is one line**; the others keep their rows. A failed search is asked again when the words
  change.
- **It closes first, then acts.** The focus goes back to where it was, unless the action has moved it.
- Actions carry `shortcut` only to show the keys; the page registers them with `useShortcuts`.

## In the CIS admin

| What | Where |
|---|---|
| Pages of the role's menu, the search (`GET /admin/search`), the action "Retry a job" | `app/_kit/AdminPalette.tsx`, `lib/adminSearch.ts` |
| `[` folds the sidebar | the kit SideNav (`app/_kit/core/SideNav.tsx`) |
| J, K: next and previous record (Compliance, Supply copy) or finding (Review Queue) | `admin/_components/ReviewPanel.tsx`, `admin/review/useFindingNav.ts` |
| A, R: move to the approve and the reject control | `admin/_components/DecisionKeys.tsx` |

**Retry job.** The row next to a failed job opens `/admin/jobs?job=<id>&act=retry`. The Jobs page takes `act` off the
address, reads the job and asks its usual question; the link alone retries nothing. Only a session that may write
(`ops.write`) and sees the Jobs page gets the row and the action.

**A while the control is off** goes to what unlocks it: the reason (Compliance), the list of what blocks the publish
(Supply copy), the step before publishing (Review Queue). Compliance and the Review Queue have no reject, so no R.

## Checks

- `frontend/lib/kitShortcuts.test.mjs`, `frontend/lib/kitCommandPalette.test.mjs`: the rules and the markup.
- `tests/e2e/visual/kit-palette.spec.ts`: the gallery entry in a browser, 1440 and 390, with axe.
- `tests/e2e/admin-routes/shortcuts.spec.ts`: `?`, Ctrl K and the switch in the CIS admin shell; `palette.spec.ts`: its
  search, retry and `[`; `review-panel.spec.ts`: J, K, A and R.
- `frontend/lib/adminSearch.test.mjs`: the rows of a search answer, and no second palette or key listener in the admin.
- The pixel baselines of the entry and its states `palette-open` and `shortcuts-open` ([kit pixel baselines](kit-pixel-baselines.md)).
