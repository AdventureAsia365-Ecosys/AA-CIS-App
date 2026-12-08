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
| Drawers and dialogs | hard-coded shadows | `--aa-elev-3`, raised surface (a lighter tone step in dark) |
| Sidebar | flat `#1F2933` | navy gradient `--aa-side-bg` to `--aa-side-bg-2`, 1px edge to the page, gold active item |
| Landing page header | plain text on the page | opt-in band: `<PageFrame band>`, a gradient from `--aa-band-top` into the page |
| Primary button | flat gold | gold gradient pill derived from `--aa-accent`, with the `--aa-btn-sheen` gloss |
| Status chip (Badge) | no border, 5px dot | light fill, 1px tone border, an icon per status tone, radius 6 |
| Warning colour | #8F5F16, the same brown-gold as the gold text (dE76 3.1) | #A04005 orange-brown (dE76 27 from the gold text) |
| Table header | 12px upper case, 0.1em tracking, on the page colour | sentence case on the sunken band `--aa-surface-sunken` |
| Form fields | border `--aa-line` (1.27:1) | `--aa-border-input` (4.02:1 card, 3:1 and more on every surface); focus: a 2px gold-deep border |
| KPI value | Fahkwang 28px | Poppins 600, tabular numerals, 30px (`--aa-type-metric`); 3px tone edge on top; icon in a tone tile |
| Vietnamese letters | system font fallback (Poppins has no Vietnamese subset) | Be Vietnam Pro after Poppins in `--aa-font-sans` |

## Role tokens

Defined in both theme blocks of `tokens.css`; `K` in `tokens.ts` names them for inline styles.

| Token | `K` | Use |
|---|---|---|
| `--aa-surface-page` | `K.surfacePage` | The canvas inside an app shell (`--aa-bg` maps to it there, see below) |
| `--aa-surface-raised` | `K.surfaceRaised` | Dialogs, drawers, menus and popovers |
| `--aa-surface-sunken` | `K.surfaceSunken` | The table header band, toolbars |
| `--aa-band-top` | `K.bandTop` | The top colour of the landing page band |
| `--aa-border-input` | `K.borderInput` | The border of a form control (WCAG 1.4.11, 3:1) |
| `--aa-elev-1` / `-2` / `-3` | `K.elev1` / `elev2` / `elev3` | Cards / popovers / drawers and dialogs |
| `--aa-btn-sheen` | `K.btnSheen` | The primary button gloss (the kit button's class sheet sets it) |
| `--aa-side-bg-2`, `--aa-side-edge`, `--aa-side-active-text` | `K.sideBg2`, `K.sideEdge`, `K.sideActiveText` | Sidebar gradient bottom stop, its edge, the active item label |
| `--aa-{success,warning,danger,info,discovery,neutral}-{text,soft,border,solid}` | `TONE[tone]` in `Badge.tsx` | The status roles: text (on card and on its soft fill), soft fill, chip border, solid (an edge or a bar, never text) |

The status text and soft values equal the legacy tone tokens the pages already read (`--aa-green`,
`--aa-kit-amber`, `--aa-info`, `--aa-purple`, `--aa-neutral-fg` and their soft fills); a test keeps them equal, so a
page that reads `K.success` or `K.amber` changes together with the chip. The danger text (`--aa-danger-text`) is a
little softer than `--aa-red`, the brand alert red that stays for solid fills (count badges, destructive buttons).

### The page canvas inside a shell

`tokens.css` maps `--aa-bg` to `--aa-surface-page` inside `[data-kit-shell="frame"]` (the kit ShellFrame). Every kit
and page use of `K.bg` inside an app shell takes the v2 canvas with no page change, while TripPlanner's public pages
(no ShellFrame) keep the cream `--aa-bg`. The contrast test checks every text token on `surface-page` too.

### Tenant themes

A tenant's brand theme (`core/brandTheme.ts`) still overrides only the accent family. The v2 parts that use the
accent derive from it at run time: the primary button gradient and edge are `color-mix()` of `var(--aa-accent)`, the
KPI tile's default edge is `var(--aa-accent)`, the sidebar active bar is the accent. A tenant page therefore gets the
same gloss on its own colour and never falls back to AA gold.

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
  tokens above; no API change.

## Checks

- `frontend/lib/tokensContrast.test.mjs`: every text pair at 4.5:1 and every non-text pair at 3:1 in both themes,
  including the new surfaces, the status chips, the sidebar gradient and the input border; warning text at least
  dE76 15 from the gold text in both themes (so warning can never drift back to the brand hue); the status roles equal
  the legacy tone tokens; the shell canvas mapping; Be Vietnam Pro after Poppins.
- `kitBadge`, `kitNeedsYouNow` (KpiTile), `kitShellFrame` (sidebar, canvas, band) and `kitButtons` tests in
  `frontend/lib/`.
- The kit gallery pixel baselines ([UI kit pixel baselines](kit-pixel-baselines.md)) were updated on purpose in the
  same pull request; the image diff is the visual review.
