// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/tokens.ts
// AA-662 — UI kit shared design tokens.
//
// The kit is brand-neutral: every component reads from `K`. AA-601 part B: `K` now returns the
// `var(--aa-…)` CSS variables defined in core/tokens.css (AA-994 S1b; the app's globals.css imports it) instead of
// the raw hex, so a single <html data-theme> switch recolours every kit component. `BRAND` (brand.ts) still holds
// hex and is read directly by the login pages and the portal `T` object, which stay light.
//
// Styling convention (whole app, AA-605): inline `style={{...}}` objects reading these tokens.
// No Tailwind classNames.

import {
  BTN_PRIMARY_TEXT,
  BTN_RADIUS,
  FONT_DISPLAY,
  FONT_MONO,
  FONT_SANS,
} from "./brand";

export const K = {
  // Accent — brand gold
  accent: "var(--aa-accent)",
  accentDeep: "var(--aa-accent-deep)",
  accentSoft: "var(--aa-accent-soft)",
  accentTint: "var(--aa-accent-tint)",
  accentBorder: "var(--aa-accent-border)",
  slate: "var(--aa-slate)",
  // Semantic
  danger: "var(--aa-red)",
  dangerSoft: "var(--aa-red-soft)",
  dangerTint: "var(--aa-red-tint)",
  dangerBorder: "var(--aa-red-border)",
  success: "var(--aa-green)",
  successSoft: "var(--aa-green-soft)",
  // Amber / warning (kit-local; admin & portal each have their own slightly different amber,
  // the kit uses one consistent value).
  amber: "var(--aa-kit-amber)",
  amberSoft: "var(--aa-kit-amber-soft)",
  // Info (blue) — used by StatusBadge for "running"/"info"; neither A nor T defines a blue, so
  // the kit owns these.
  info: "var(--aa-info)",
  infoSoft: "var(--aa-info-soft)",
  // Purple — kit tone
  purple: "var(--aa-purple)",
  purpleSoft: "var(--aa-purple-soft)",
  // Neutral tone (gray pill)
  neutralBg: "var(--aa-neutral-bg)",
  neutralFg: "var(--aa-neutral-fg)",
  // Neutrals
  ink: "var(--aa-ink)",
  ink2: "var(--aa-ink2)",
  ink3: "var(--aa-ink3)",
  body: "var(--aa-body)",
  muted: "var(--aa-muted)",
  muted2: "var(--aa-muted2)",
  bg: "var(--aa-bg)",
  card: "var(--aa-card)",
  line: "var(--aa-line)",
  line2: "var(--aa-line2)",
  // Panel band (a dialog footer, a toolbar strip): one step off the card colour in both themes (AA-994 S4a, from the
  // Booking ConfirmDialog footer).
  panel: "var(--aa-panel-bg0)",
  // AA-1008 (S6e/S6f): the tokens app shells and their pages read as raw var() strings before (aa-kit/no-raw-aa-var):
  // the dark sidebar (ground, card band, text levels, titles), text on the accent and on a solid fill, the hero
  // ground, the dialog scrim, the stronger semantic borders, the deep amber text and the three elevation shadows.
  sideBg: "var(--aa-side-bg)",
  sidePanel: "var(--aa-side-panel)",
  sideText: "var(--aa-side-text)",
  sideText2: "var(--aa-side-text2)",
  sideText3: "var(--aa-side-text3)",
  sideTitle: "var(--aa-side-title)",
  onAccent: "var(--aa-on-accent)",
  onSolid: "var(--aa-on-solid)",
  // AA-1199: text on a solid danger fill (count badges): white in light, dark ink in dark (white is 2.8:1 there).
  onDanger: "var(--aa-on-danger)",
  heroBg: "var(--aa-hero-bg)",
  scrim: "var(--aa-scrim)",
  successBorder: "var(--aa-green-border)",
  successBg2: "var(--aa-green-bg2)",
  amberDeep: "var(--aa-amber-deep)",
  // Elevation (both themes: a soft ink shadow in light, a deeper black one in dark).
  shadowSm: "var(--aa-shadow-sm)",
  shadowMd: "var(--aa-shadow-md)",
  shadowLg: "var(--aa-shadow-lg)",
  // Visual refresh v2 (S308, direction A+; tokens.css "Visual refresh v2"): the role surfaces, the input border, the
  // header band, the sidebar gradient stop / edge / active label, the elevation levels (1 cards, 2 popovers, 3 drawers
  // and dialogs) and the primary button sheen. Status roles: STATUS below (read by Badge.tsx TONE).
  surfacePage: "var(--aa-surface-page)",
  surfaceRaised: "var(--aa-surface-raised)",
  surfaceSunken: "var(--aa-surface-sunken)",
  bandTop: "var(--aa-band-top)",
  borderInput: "var(--aa-border-input)",
  sideBg2: "var(--aa-side-bg-2)",
  sideEdge: "var(--aa-side-edge)",
  sideActiveText: "var(--aa-side-active-text)",
  elev1: "var(--aa-elev-1)",
  elev2: "var(--aa-elev-2)",
  elev3: "var(--aa-elev-3)",
  elevDrawer: "var(--aa-elev-drawer)",
  btnSheen: "var(--aa-btn-sheen)",
  // The primary button's gradient and drop amounts (percentages, not colours; tokens.css explains the direction rule).
  btnLift: "var(--aa-btn-lift)",
  btnSink: "var(--aa-btn-sink)",
  btnDrop: "var(--aa-btn-drop)",
  btnDropFar: "var(--aa-btn-drop-far)",
  btnDropBase: "var(--aa-btn-drop-base)",
  // How far the primary button's 1px edge mixes the accent towards black (S308 review: a token like the fill amounts).
  btnEdge: "var(--aa-btn-edge)",
  // Light text on a dark panel in both themes (chart tooltip, toast).
  onDark: "var(--aa-on-dark)",
  // Role tier (AA-1227; tokens.css "Role tier"): what a colour is for, not its hue. Prefer these in new code; the hue
  // names above stay for existing pages. fg = text; gold as text only through fgAccent, gold as a fill fillAccent.
  surfaceCard: "var(--aa-surface-card)",
  surfaceInverse: "var(--aa-surface-inverse)",
  fgPrimary: "var(--aa-fg-primary)",
  fgBody: "var(--aa-fg-body)",
  fgSubtle: "var(--aa-fg-subtle)",
  fgLink: "var(--aa-fg-link)",
  fgAccent: "var(--aa-fg-accent)",
  fgOnInverse: "var(--aa-fg-on-inverse)",
  fgOnInverseSubtle: "var(--aa-fg-on-inverse-subtle)",
  fillAccent: "var(--aa-fill-accent)",
  fillAccentHover: "var(--aa-fill-accent-hover)",
} as const;

/** The status roles of tokens.css (S308 v2): text (on card and on its soft fill), soft fill, the 1px chip border and the
 *  solid (a KPI tone edge, a bar; an indicator on the card, not a text colour). Read through here, never as a raw
 *  `var(--aa-…)` string: lib/kitBadge.test.mjs checks every name exists in both theme blocks. Neutral's soft fill is
 *  --aa-neutral-bg. The legacy K names (K.success, K.amber, …) carry the same text and soft values. */
const statusRole = (name: string, soft = `${name}-soft`) => ({
  text: `var(--aa-${name}-text)`,
  soft: `var(--aa-${soft})`,
  border: `var(--aa-${name}-border)`,
  solid: `var(--aa-${name}-solid)`,
});
export const STATUS = {
  success: statusRole("success"),
  warning: statusRole("warning"),
  danger: statusRole("danger"),
  info: statusRole("info"),
  discovery: statusRole("discovery"),
  neutral: statusRole("neutral", "neutral-bg"),
} as const;

// AA-601 part B — alpha(color, pct): a translucent version of a colour that works with CSS
// variables. The old hex-alpha-suffix trick (appending two hex digits) breaks when `color` is a
// (you cannot concatenate an alpha byte onto a `var()` string). color-mix mixes the colour with
// `transparent`, so it accepts a var() too. pct is the opacity percentage (0–100).
// e.g. alpha(A.accent, 8) → "color-mix(in srgb, var(--aa-accent) 8%, transparent)".
export function alpha(color: string, pct: number): string {
  return `color-mix(in srgb, ${color} ${pct}%, transparent)`;
}

export const serif = FONT_DISPLAY;
export const sans = FONT_SANS;
export const mono = FONT_MONO;

// ── Date formatting (AA-752) ────────────────────────────────────────────────
// One date format across the whole admin: en-GB, numeric day, short month, numeric year.
//   formatDate("2026-10-09T14:05:00Z")     -> "9 Oct 2026"
//   formatDateTime("2026-10-09T14:05:00Z") -> "9 Oct 2026, 14:05"
// null / undefined / unparseable input -> "—". A fixed locale per UI language (not the runtime locale) so a
// stored row reads the same for every admin, server-render and client-render alike: `en-GB` by default, `vi-VN`
// when the second argument is "vi" (AA-994: "9 thg 10, 2026"). In a component, `useFormat()` (core/useI18n.ts)
// binds the current UI language.
const DATE_LOCALE = { en: "en-GB", vi: "vi-VN" } as const;

export function formatDate(input: string | number | Date | null | undefined, lang: "en" | "vi" = "en"): string {
  if (input == null || input === "") return "—";
  const d = input instanceof Date ? input : new Date(input);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleDateString(DATE_LOCALE[lang] ?? "en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function formatDateTime(input: string | number | Date | null | undefined, lang: "en" | "vi" = "en"): string {
  if (input == null || input === "") return "—";
  const d = input instanceof Date ? input : new Date(input);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString(DATE_LOCALE[lang] ?? "en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export { BTN_RADIUS, BTN_PRIMARY_TEXT };

// ── Scales (AA-1201, S300 UI audit sec. 6.2-6.3) ────────────────────────────────────────────────────────────────
// One type, space and radius scale, defined in core/tokens.css; lib/kitScale.test.mjs checks these maps against it.
// Page code takes a step from here instead of a number: the staged lint rules aa-kit/no-raw-font-size and
// aa-kit/no-raw-spacing (core/eslint-kit.mjs) count raw literals, and each app's count may only shrink.

/** Productive type scale (admin apps, agency app), font sizes: caption 12 (the floor), small 13, body 14 (default UI
 *  and table text), h3 16 (section title), h2 20 (sub-page or drawer title), h1 24 (the page title), metric 30 (KPI
 *  value, with tabular-nums). The public pages keep the fluid --aa-text-* scale (Tailwind text-display/h1/h2/h3). */
export const TYPE = {
  caption: "var(--aa-type-caption)",
  small: "var(--aa-type-small)",
  body: "var(--aa-type-body)",
  h3: "var(--aa-type-h3)",
  h2: "var(--aa-type-h2)",
  h1: "var(--aa-type-h1)",
  metric: "var(--aa-type-metric)",
} as const;
export type TypeStep = keyof typeof TYPE;

/** The line height that goes with each TYPE step (16, 18, 20, 24, 28, 32, 36 px). */
export const LEADING: { readonly [S in TypeStep]: string } = {
  caption: "var(--aa-leading-caption)",
  small: "var(--aa-leading-small)",
  body: "var(--aa-leading-body)",
  h3: "var(--aa-leading-h3)",
  h2: "var(--aa-leading-h2)",
  h1: "var(--aa-leading-h1)",
  metric: "var(--aa-leading-metric)",
};

/** fontSize + lineHeight of a step, to spread into a style object: `style={{ ...TEXT.body, color: K.ink }}`. */
export const TEXT = Object.fromEntries(
  (Object.keys(TYPE) as TypeStep[]).map((s) => [s, { fontSize: TYPE[s], lineHeight: LEADING[s] }]),
) as { readonly [S in TypeStep]: { readonly fontSize: string; readonly lineHeight: string } };

/** Every step of the spacing scale (px): 0, 2, 4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 96. */
export const SPACE_STEPS = {
  0: 0, 0.5: 2, 1: 4, 2: 8, 3: 12, 4: 16, 5: 20, 6: 24, 7: 32, 8: 40, 9: 48, 10: 64, 11: 96,
} as const;
export type SpaceStep = keyof typeof SPACE_STEPS;

/** One step of the spacing scale as its CSS variable: space(2) -> "var(--aa-space-2)" (8 px), space(0.5) -> 2 px. */
export function space(step: SpaceStep): string {
  return `var(--aa-space-${String(step).replace(".", "_")})`;
}

/** The common spacing steps by name (4 px base). xs 4 and sm 8 inside controls, md 12 and lg 16 between parts of a
 *  component, xl 24 between components, 2xl 32 and up for page layout. Use in a style object (`gap: SPACE.sm`) or a
 *  shorthand (`padding: `${SPACE.sm} ${SPACE.md}``); 20 px is space(5). */
export const SPACE = {
  "2xs": space(0.5),
  xs: space(1),
  sm: space(2),
  md: space(3),
  lg: space(4),
  xl: space(6),
  "2xl": space(7),
  "3xl": space(8),
  "4xl": space(9),
  "5xl": space(10),
  "6xl": space(11),
} as const;

/** A spacing step pulled the other way, for a negative margin: negSpace(3) -> "calc(-1 * var(--aa-space-3))" (-12 px).
 *  Use it to tuck an element under a section title or over a parent's padding; never type a negative length. */
export function negSpace(step: SpaceStep): string {
  return `calc(-1 * ${space(step)})`;
}

/** The 1 px border width (--aa-hairline). */
export const HAIRLINE = "var(--aa-hairline)";
/** -1 px: tabs or a joined card drawn over the neighbour's 1 px border, and the visually-hidden margin. */
export const NEG_HAIRLINE = `calc(-1 * ${HAIRLINE})`;

/** The page frame inset (--aa-frame-inset, 36 px on desktop): the side padding of PageFrame, and of any split-page
 *  band, sticky bar or table wrapper that must line up with the page title. Not a spacing step on purpose (snapping
 *  it to 32 misaligns those bands). Phone: the apps narrow the frame to 16 px, `isPhone ? SPACE.lg : FRAME_INSET`. */
export const FRAME_INSET = "var(--aa-frame-inset)";
/** The padding of a standard PageFrame: 28 px top, the frame inset at the sides, 56 px bottom. A page that scrolls its
 *  own pane (an editor beside a fixed bar) reuses it so its content keeps the frame's position. */
export const FRAME_PADDING = `28px ${FRAME_INSET} 56px`;

/** Window widths in px at which a record page (RecordLayout) gets its second and third column: 1024 is the desktop
 *  cut of tokens.css, 1440 the wide PageFrame. Phones: PHONE_QUERY (useMediaQuery.ts). */
export const COLUMN_BREAKPOINTS = { two: 1024, three: 1440 } as const;

/** Radii in px, equal to --aa-radius-* in tokens.css: sm 6 (badges, chips), md 8 (inputs, square buttons), lg 12
 *  (cards, drawers, tiles), xl 16 (dialogs, hero cards), 2xl 24 (hero search), pill. */
export const RADIUS = { sm: 6, md: 8, lg: 12, xl: 16, "2xl": 24, pill: BTN_RADIUS } as const;
