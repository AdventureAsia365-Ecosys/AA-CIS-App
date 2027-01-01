# UI kit: where a token value comes from

Every `--aa-*` value of the UI kit is defined in `frontend/design-tokens/`, four JSON files in the DTCG format
(Design Tokens Community Group, 2025.10). `npm run kit:tokens` writes the values into
`frontend/app/_kit/core/tokens.css`, which stays the only CSS file that defines them and the only one the apps load.
Root ADR 0016 decision 4 (one token set) does not change.

| File | Holds | Block in `tokens.css` |
|---|---|---|
| `base.tokens.json` | What no theme changes: fonts, type sizes, radius, space, layers, motion, table density; also the 1024 px, reduced-motion and per-density values | `:root`, the media query, `html[data-motion="reduce"]`, `[data-density="…"]` |
| `theme.light.tokens.json` | The light values | `:root, [data-theme="light"]` |
| `theme.dark.tokens.json` | The dark values, the same names | `[data-theme="dark"]` |
| `roles.tokens.json` | The roles that refer to a theme token (`fg-primary` is `ink`); also the canvas inside an app shell | `:root, body, [data-theme]`, `[data-kit-shell="frame"]` |

## Change a value

1. Edit the JSON. A token with a `css` text: edit that text. Any other colour: edit its `hex`. Any other token: edit
   `$value`. The script makes the rest of `$value` again, so one edit is enough.
2. From `frontend/`: `npm run kit:tokens`. It prints each value that changed.
3. `tokens.css` is a kit core file: run `npm run kit:manifest`, update the pixel baselines on purpose
   ([UI kit pixel baselines](kit-pixel-baselines.md)) and sync the consumers.

A value edited in `tokens.css` alone fails `lib/kitTokensSource.test.mjs` with the token and the JSON file to edit, and
the next `npm run kit:tokens` writes the JSON value back.

## Add or remove a token

The script replaces values and nothing else: the order, the selectors and the comments of `tokens.css` stay, because the
comments hold the contrast reasons. A new token therefore needs a line in both places, the JSON and `tokens.css` (with
its reason), and a removed one leaves both. A name in only one of the two fails with that name.

## Shape of a token

```json
"slate": { "$type": "color", "$value": { "colorSpace": "srgb", "components": [0.2078, 0.2863, 0.3686], "alpha": 1, "hex": "#35495E" }, "$extensions": { "com.adventureasia.css": { "name": "--aa-slate", "tier": "palette" } } }
```

- The path is `<tier>.<CSS name without --aa->`.
- `css` holds the CSS text where DTCG has no exact form: `clamp()`, `rem`, font stacks, shadows, percentages, easing,
  translucent colours, `color-mix()`. That text is what `tokens.css` gets. `$value` is then the nearest DTCG value: the
  largest size of a `clamp()`, a fraction for a percentage, the starting colour of a `color-mix()`.
- `scopes`, at the top of a file, holds the values set under another selector, as CSS text.
- A reference is `{palette.green}`. In a theme file the script writes the value it leads to; in `roles.tokens.json` it
  writes `var(--aa-green)`.

## Tiers

| Tier | Names | May refer to |
|---|---|---|
| `scale` | Everything in `base.tokens.json` | nothing |
| `palette` | The hue names and the neutrals (`accent`, `green`, `ink`, `card`, `line`) | palette |
| `role` | Status roles, `surface-*`, `fg-*`, `fill-*`, `on-*`, `elev-*` and the other names that say a use | role, palette |
| `component` | `side-*`, `btn-*`, `chart-*`, `focus-*` | any theme tier |

Three roles refer upwards, to a sidebar colour: `surface-inverse`, `fg-on-inverse` and `fg-on-inverse-subtle`. They were
defined over the older `side-*` names, and turning the link round would change `tokens.css`. The list is fixed in
`lib/kitTokens.mjs` (`UPWARD_LINKS`): a new upward link fails.

Eight status roles are references because they are equal on purpose, in both themes: `success-text` and `success-soft`
(green), `warning-text` and `warning-soft` (kit-amber), `info-text` (info), `discovery-text` and `discovery-soft`
(purple), `neutral-text` (neutral-fg). Two colours that only happen to be equal stay two values: `danger-soft` and
`red-soft` are the same in light and differ in dark.

## Figma variables

The same command writes `frontend/design-tokens/figma/`: the light and dark theme files (one collection, two modes) and
the theme-free scale. The [README](../../frontend/design-tokens/figma/README.md) there has the import steps, what the
import needs, and the tokens a Figma variable cannot hold (shadows, easing, fluid sizes, percentages). The flow is one
way, code to Figma. `lib/kitTokensFigma.mjs` makes the files and `lib/kitTokensFigma.test.mjs` checks them.

## Code and checks

- `frontend/lib/kitTokens.mjs`: the reader, the checks and the writer. Node only, no package: the contrast test runs
  before `npm ci`. `frontend/scripts/kit-tokens.mjs` is the command; `--check` only reports.
- `frontend/lib/kitTokensSource.test.mjs`: `tokens.css` equals the source byte for byte, planted errors fail with the
  token name, and the readers of the JSON and of the CSS give the same values and contrast ratios.
- `frontend/lib/tokensContrast.test.mjs` and `kitBrandTheme.test.mjs` read the values from the JSON.
- `core/brand.ts` (pages that are always light) still holds its own hex values.
