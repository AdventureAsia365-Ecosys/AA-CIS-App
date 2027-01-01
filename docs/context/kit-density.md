# UI kit: table density

A person chooses how dense the tables are: **comfortable** or **compact**. The choice is kept in the browser. The canonical
code is in `frontend/app/_kit/core` of this repo; the other apps get byte-identical copies through the kit sync (root
ADR 0016). See it in the kit gallery (admin Platform > UI kit), entry **Table density**.

**Status:** the CIS admin has the switch, in the top bar between the language and the theme. No app has an admin setting for
its default yet, so the default is comfortable everywhere. Booking and AA-Partner do not use it yet.

## Parts

| Part | What it does |
|---|---|
| `core/density.ts` | `createDensityStore({ storageKey })`: the person's choice, the app's default, the script for the root layout; `cellPadding()` of a DataTable |
| `core/useDensity.ts` | `useDensity(store)`: the density that applies and the setter |
| `core/DensitySwitch.tsx` | The switch: two icon buttons, 30 x 26 px, named in English and Vietnamese |
| `--aa-density-*` in `core/tokens.css` | The values, from `design-tokens/base.tokens.json` |

| Variable | Comfortable | Compact |
|---|---|---|
| `--aa-density-cell-x` (left and right of a cell) | 16 px | 10 px |
| `--aa-density-cell-y` (above and below a cell) | 13 px | 6 px |
| `--aa-density-head-y` (above and below a column header) | 10 px | 6 px |

Comfortable is the look the kit had before the setting. A compact row with one line of plain text is about 32 px high. The
text size does not change.

## Which density applies

1. A table with an explicit `compact`, true or false, keeps its own padding and ignores the density.
2. An element with its own `data-density` fixes the density of the tables inside it.
3. The person's choice (`localStorage`). It is stored even when it equals the default, so a later change of the default does
   not move that person.
4. The app's default: the argument of `restoreScript()`. Without one, or with an unknown value, comfortable.

On a phone a table is a list of cards, and the density changes nothing there.

## Use it in an app

```tsx
// app/_kit/density.ts (no "use client": the server layout reads the script)
export const densityStore = createDensityStore({ storageKey: "cis_density" });

// app/layout.tsx, in <head>: sets <html data-density> before the first paint
<script nonce={nonce} dangerouslySetInnerHTML={{ __html: densityStore.restoreScript(appDefault) }} />

// the top bar
const [density, setDensity] = useDensity(densityStore);
<DensitySwitch density={density} onChange={setDensity} />
```

## Rules

- A new table leaves `compact` out, so it follows the person. Pass it only when the table must not change.
- Style with the variables, not with the value of the hook: the variables are right before React runs.
- A row, a header and a control stay at least 24 px high in both densities (WCAG 2.5.8).
  `tests/e2e/visual/kit-density.spec.ts` measures it.
