# UI kit: visual refresh v2 (direction A+ "Warm depth")

Reference for the look every staff and agency app gets from the kit since the S308 visual refresh. The tech lead
chose direction **A+** on 08/12/2026: the base "Warm depth" (the AA cream, gold and ink, with depth), plus the status
chip of direction B and the KPI tile of direction C. The canonical code is in `frontend/app/_kit/core` of this repo;
Booking, AA-Partner and TripPlanner get byte-identical copies through the kit sync (root ADR 0016). Every value is a
token in `core/tokens.css`: no page sets a colour, a shadow or a gradient of its own.

## What changed, at a glance

| Part | Before | v2 |
|---|---|---|
| Page canvas inside an app shell | `--aa-bg` #F8F6F2 (card on page 1.08:1) | `--aa-surface-page` #EFEAE0, one warm step darker, so white cards lift off it |
| Cards, sections, KPI tiles, table shells | 1px hairline only | `--aa-elev-1`: a navy-tinted two-layer shadow and a 1px top highlight |
| Popovers, menus, toasts | hard-coded `rgba(0,0,0,x)` shadows | `--aa-elev-2`, raised surface |
| Dialogs | hard-coded shadows | `--aa-elev-3`, raised surface (a lighter tone step in dark) |
| Drawers | a left-cast shadow | `--aa-elev-drawer` (level 3 cast to the left, so the full-height panel's edge does not rest on the 1px line), raised surface |
| Sidebar | flat `#1F2933` | navy gradient `--aa-side-bg` to `--aa-side-bg-2`, 1px edge to the page, gold active item |
| Landing page header | plain text on the page | opt-in band: `<PageFrame band>`, a gradient from `--aa-band-top` into the page |
| Primary button | flat gold | gold gradient pill derived from `--aa-accent` (moves away from the label colour), the `--aa-btn-sheen` gloss and an `--aa-accent-deep` drop |
| Status chip (Badge) | no border, 5px dot | light fill, 1px tone border, an icon per status tone, radius 6 |
| Warning colour | #8F5F16, the same brown-gold as the gold text (dE76 3.1) | #A04005 orange-brown (dE76 27 from the gold text) |
| Table header | 12px upper case, 0.1em tracking, on the page colour | sentence case on the sunken band `--aa-surface-sunken` |
| Form fields | border `--aa-line` (1.27:1) | `--aa-border-input` (4.02:1 card, 3:1 and more on every surface); focus: a 2px gold-deep border |
| KPI value | Fahkwang 28px | Poppins 600, tabular numerals, 30px (`--aa-type-metric`); 3px tone edge on top; icon in a tone tile |
| Vietnamese letters | system font fallback (Poppins has no Vietnamese subset) | Be Vietnam Pro after Poppins in `--aa-font-sans` |

## Role tokens

Defined in both theme blocks of `tokens.css`; `K` in `tokens.ts` names them for inline styles.
Their values come from `frontend/design-tokens/` ([UI kit tokens source](kit-tokens-source.md)).

| Token | `K` | Use |
|---|---|---|
| `--aa-surface-page` | `K.surfacePage` | The canvas inside an app shell (`--aa-bg` maps to it there, see below) |
| `--aa-surface-raised` | `K.surfaceRaised` | Dialogs, drawers, menus and popovers |
| `--aa-surface-sunken` | `K.surfaceSunken` | The table header band, toolbars |
| `--aa-band-top` | `K.bandTop` | The top colour of the landing page band |
| `--aa-border-input` | `K.borderInput` | The border of a form control (WCAG 1.4.11, 3:1) |
| `--aa-elev-1` / `-2` / `-3` | `K.elev1` / `elev2` / `elev3` | Cards / popovers, menus, toasts / dialogs |
| `--aa-elev-drawer` | `K.elevDrawer` | The right drawer: level 3 cast to the left |
| `--aa-btn-sheen` | `K.btnSheen` | The primary button's top highlight (the kit button's class sheet sets it) |
| `--aa-btn-lift`, `--aa-btn-sink` | `K.btnLift`, `K.btnSink` | How far the primary gradient mixes the accent towards white (top) and black (bottom); kit 18% / 0% |
| `--aa-btn-drop`, `--aa-btn-drop-far`, `--aa-btn-drop-base` | `K.btnDrop`, `K.btnDropFar`, `K.btnDropBase` | The primary drop shadow: `--aa-accent-deep` at these alphas (light), a plain black drop (dark) |
| `--aa-btn-edge` | `K.btnEdge` | How far the primary button's 1px edge mixes the accent towards black; 14% |
| `--aa-side-bg-2`, `--aa-side-edge`, `--aa-side-active-text` | `K.sideBg2`, `K.sideEdge`, `K.sideActiveText` | Sidebar gradient bottom stop, its edge, the active item label |
| `--aa-{success,warning,danger,info,discovery,neutral}-{text,soft,border,solid}` | `STATUS.<role>.text/soft/border/solid` (`tokens.ts`; `TONE[tone]` in `Badge.tsx` reads them) | The status roles: text (on card and on its soft fill), soft fill, chip border, solid (an indicator on the card: an edge or a bar, never text). Neutral's soft fill is `--aa-neutral-bg` |

### Role tier: text, fill and surface roles (AA-1227)

A second set of role names says what a colour is for, over the same values (S300 UI audit 5.4). Each is a `var()` of
one theme token in the `:root, body, [data-theme]` block of `tokens.css`, so nothing changes on screen and nothing can drift. Prefer
them in new code; the hue names stay for existing pages until a codemod moves them.

| Token | `K` | Is | Use |
|---|---|---|---|
| `--aa-surface-card` | `K.surfaceCard` | `--aa-card` | Cards, sections, tiles |
| `--aa-surface-inverse` | `K.surfaceInverse` | `--aa-side-bg` | The dark sidebar and tooltips (dark in both themes) |
| `--aa-fg-primary` / `-body` / `-subtle` | `K.fgPrimary` / `fgBody` / `fgSubtle` | `--aa-ink` / `--aa-body` / `--aa-muted` | Titles and values / running text / secondary text |
| `--aa-fg-link` | `K.fgLink` | `--aa-blue-link` | A link in running text |
| `--aa-fg-accent` | `K.fgAccent` | `--aa-accent-deep` | The one gold text: an active label, a crumb, a gold link |
| `--aa-fg-on-inverse` / `-subtle` | `K.fgOnInverse` / `fgOnInverseSubtle` | `--aa-side-text` / `--aa-side-text2` | Text and group titles on the inverse surface |
| `--aa-fill-accent` / `-hover` | `K.fillAccent` / `fillAccentHover` | `--aa-accent` / the accent 10% towards black | The brand fill (primary button, active marker); never text. Label: `--aa-on-accent` |

Rules the tests hold: gold is a fill and a signature, as text only through `fg-accent` (no `fg-*` role resolves to the
brand gold); text roles take the `fg` prefix because `--aa-text-*` is the expressive type scale (sizes); the block is
declared on `body` too, because a tenant theme overrides the accent family there and a `var()` resolves where it is
declared (a root-only alias would keep AA gold on a tenant page); and on every `[data-theme]` element, so a subtree
that pins its own theme (a sign-in frame, a legal page pinned light) re-resolves the roles against its own theme
instead of inheriting the outer theme's values. `lib/tokensContrast.test.mjs` checks every text role
on every surface role in both themes.

The status text and soft values equal the legacy tone tokens the pages already read (`--aa-green`,
`--aa-kit-amber`, `--aa-info`, `--aa-purple`, `--aa-neutral-fg` and their soft fills); a test keeps them equal, so a
page that reads `K.success` or `K.amber` changes together with the chip. The danger text (`--aa-danger-text`) is a
little softer than `--aa-red`, the brand alert red that stays for solid fills (count badges, destructive buttons).

### The page canvas inside a shell

`tokens.css` maps `--aa-bg` to `--aa-surface-page` inside `[data-kit-shell="frame"]` (the kit ShellFrame). Every kit
and page use of `K.bg` inside an app shell takes the v2 canvas with no page change, while TripPlanner's public pages
(no ShellFrame) keep the cream `--aa-bg`. The contrast test checks every text token on `surface-page` too.

**Card-only colours.** The canvas is one step darker than `--aa-bg`, so a few legacy strong tones that read on a card
do not read on it. Text: `--aa-amber-strong` (4.19:1 on the canvas), `--aa-amber-orange` (4.32), `--aa-blue-deep`
(4.31): use them on a card, a raised surface or a pill only; page text uses the role tokens. Indicator fills at 3:1 on
the card only: `--aa-green-strong`, `--aa-warning-solid`, `--aa-amber-orange2` (2.66 to 2.93:1 on the canvas, the
sunken band and the header band). `lib/tokensContrast.test.mjs` lists them, and any other text token checked on the
card must also read on the canvas.

### Chart colours and the Sparkline (AA-1232)

Charts take their colours from the kit, never from the status or brand hues. `tokens.css` holds eight categorical
series slots per theme, `--aa-chart-1` to `--aa-chart-8` (ink blue, a darker gold, rose, green, violet, teal, brick,
plum: the validated palette of the S300 UI audit), and the chart chrome as roles: `--aa-chart-grid` (line2),
`--aa-chart-axis` (the input border), `--aa-chart-label` (muted) and the tooltip pair `--aa-chart-tooltip-bg` /
`--aa-chart-tooltip-fg`. Code reads them through `core/chart.ts`: `CHART_SERIES` (slot order), `seriesColor(i)`,
`CHART` (chrome), `CHART_TOOLTIP` (the Recharts tooltip props) and `CHART_PAIRS_MAX` (3).

- Take the slots in order and never reorder them: the order is what keeps neighbours apart. A chart that compares
  every pair (scatter, map, small multiples) uses slots 1 to 3; from a ninth series on, fold into "Other".
- Status in a chart (a limit line, an error count, an outcome) uses the status roles (`STATUS.warning.solid`,
  `STATUS.danger.solid`, …) with a label, never a slot. Text never takes a series colour.
- Recharts draws colours as SVG attributes, so a page resolves the tokens with `useChartColors({...})` (it accepts
  `var(--x)` and `--x`). A chart drawn inside an `aria-hidden` wrapper sets `accessibilityLayer={false}`.
- **Sparkline** (`core/Sparkline.tsx`): a small trend line beside a number, plain SVG. The drawing is
  `aria-hidden="true" focusable="false"` (never a tab stop) and a visually hidden sentence says the trend ("Trend over
  12 points, from 3.1 to 4.2", or the caller's `summary`). Props: `values` (oldest first, null is a gap), `format`,
  `color` (default slot 1), `area`, `min` / `max`, `marks` (limit lines in a status tone), `width`, `height`. KpiTile's
  `trend` draws it. Gallery entry **Chart colours and sparkline**.

### Tenant themes

A tenant's brand theme (`core/brandTheme.ts`) still overrides only the accent family. Its `accent-deep` (links, crumbs,
the secondary button label) is checked on the card, `--aa-bg`, the tint, the soft fill and the app shell canvas
(`surface-page`, the darkest light surface it sits on); a value under 4.5:1 on any of them is dropped (S308 review: a
blue at 4.70:1 on `--aa-bg` drew 4.24:1 on the canvas). The v2 parts that use the
accent derive from it at run time: the primary button gradient and edge are `color-mix()` of `var(--aa-accent)`, its
drop shadow is `var(--aa-accent-deep)` (a blue tenant gets a blue drop, not a brown one), the KPI tile's default edge
is `var(--aa-accent)`, the sidebar active bar is the accent. A tenant page therefore gets the same gloss on its own
colour and never falls back to AA gold.

**The gradient moves away from the label.** `brandTheme.ts` checks the label (`--aa-on-accent`) against the flat
accent. A gradient whose top is lighter than the accent lowers a white label's contrast (white on #2563EB: 5.17:1 flat,
3.76:1 on a top mixed 18% towards white), so the direction follows the label: a label darker than the accent (the
kit's gold, a yellow tenant) lifts the top towards white (`--aa-btn-lift` 18%); a lighter label (white on blue, teal,
slate) keeps the top at the flat accent and sinks the bottom towards black (`brandThemeCss` writes
`--aa-btn-lift:0%;--aa-btn-sink:18%` next to that accent, light and dark). Every stop then contrasts with the label at
least as much as the flat accent, which is the pair already checked. `lib/kitBrandTheme.test.mjs` checks the label on
both stops for a set of common tenant accents in both themes; `lib/tokensContrast.test.mjs` does it for the kit's own
gold (8.82:1 light, 10.22:1 dark on the top stop). The kit's top stop is #E1A94F (the accent mixed 18% towards
white), a little lighter and less saturated than the audit artboard's #E6A740 (8.80:1); it is derived from the accent
so a tenant gets the same gloss.

The hover state (`filter: brightness(.96)`) still darkens every primary button by 4%. For a tenant with a dark label
right at 4.5:1 on its accent this dips under 4.5:1 while hovered; the kit gold keeps 6.8:1. Not guarded yet.

## Components

- **Badge** (`core/Badge.tsx`, re-exported by `primitives.tsx`): `tone` picks the fill, border, text colour and icon
  (success a check, warning a clock, danger an alert, info an info mark, purple a sparkle; neutral and accent are
  labels and have no icon). `dot={false}` hides the icon (role or count chips); `icon` gives another icon, `icon={null}`
  none. The icon is decorative (`aria-hidden`): the label says the status.
- **KpiTile**: `tone` (new, optional) sets the 3px edge and the icon tile; default `valueTone`, else the accent. The
  `icon` now sits in a 28px tile (22px at `size="sm"`) tinted in the tone, left of the label. No prop was removed.
- **PageFrame**: `band` (new, optional) draws the header band. Use it on landing pages (Today, an app's home); a list
  or detail page leaves it off.
- **ShellFrame**: owns the sidebar surface. The gradient and edge override the app sidebar slot's own solid
  `--aa-side-bg` (`!important` in the shell sheet), so Booking and the agency app get them with the kit sync. The
  active item look (gold tint, 3px bar, `--aa-side-active-text`) is drawn by each app's own sidebar; CIS has it,
  Booking and the agency app take it with the one app shell work.
- **DataTable, Section, Drawer, Modal, RowMenu, Toast, InfoTip, FilterBar, form controls, NeedsYouNow**: read the role
  tokens above; no API change. The DataTable toolbar search box and the rows-per-page select draw
  `--aa-border-input` (3:1) like every other field, and the search box takes FilterBar's focus (an accent-deep border
  and 1px ring; the `aa-kit-filter-control` class keeps the `focus.css` field outline off it). Every overlay (dialog, drawer, menu, popover, toast) paints `--aa-surface-raised`.
- **Form field focus** (accepted, S308 review): a focused kit control changes its 1px `--aa-border-input` to a 2px
  `--aa-accent-deep` border. The two colours are close in luminance (1.45:1 light, 2.52:1 dark), so the state is
  carried by the doubled width and the hue change, not by contrast between the states. WCAG 2.4.7 (AA) asks only for a
  visible indicator, and the border itself keeps 3:1 against the surface. The kit keeps fields free of the button halo
  (`core/focus.css`); a halo for `.aa-kit-control:focus-visible` is the option if users report it.

- **Accessibility fixes (AA-1230)**: the DataTable loading skeleton is a `role="status"` region; a column whose header
  is `""` (an actions column) has a visually hidden "Actions" header (`columnLabel`, also in the column menu and the
  phone card); the NavGroup header is at least 32 px tall (`NAV_GROUP_HEADER_MIN_HEIGHT`, WCAG 2.5.8) whatever padding
  an app gives it. The CIS sidebar items, its logo and the phone bottom nav items are links.

## Checks

- `frontend/lib/tokensContrast.test.mjs`: every text pair at 4.5:1 and every non-text pair at 3:1 in both themes,
  including the new surfaces, the status chips, the sidebar gradient and the input border; warning text at least
  dE76 15 from the gold text in both themes (so warning can never drift back to the brand hue); the status roles equal
  the legacy tone tokens; the shell canvas mapping; Be Vietnam Pro after Poppins.
- The same test checks the composited pairs: `--aa-on-accent` on both stops of the primary gradient, and
  `--aa-side-active-text` on the active item tint (the accent at 18%) over both sidebar stops (6.50:1 light,
  7.00:1 dark at the weaker stop).
- The same test checks the chart slots (AA-1232): pinned to the audit's palette and order, 3:1 or more on every chart
  surface, neighbours CIEDE2000 15 or more with normal vision and 7.5 or more under protan, deutan and tritan
  simulation (slots 1 to 3 every pair), the chrome labels at 4.5:1 and the axis at 3:1. `kitChart.test.mjs` checks the
  Sparkline and that no chart inside an `aria-hidden` wrapper keeps the Recharts keyboard layer.
- `kitBrandTheme` (the label on both gradient stops for tenant accents, light and dark), `kitBadge`, `kitNeedsYouNow`
  (KpiTile), `kitShellFrame` (sidebar, canvas, band) and `kitButtons` tests in `frontend/lib/`.
- The kit gallery pixel baselines ([UI kit pixel baselines](kit-pixel-baselines.md)) were updated on purpose in the
  same pull request; the image diff is the visual review.
