// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/brand.ts (was app/_brand/tokens.ts)
// AA-605 — single source of Adventure Asia brand tokens for BOTH the admin UI
// (admin/_components/adminUi.tsx, `A`) and the tenant portal (portal/_components/ui.tsx, `T`).
// Values come from the live adventure.asia site (audited 24/09/2026): gold primary button
// #DB9628 -> hover #9E6E16, outline border #DDA64E, text #33363D, cream bg #F8F6F2, slate
// secondary #35495E, alert red #C20101; Fahkwang headings + Poppins body; pill buttons.
// `A` and `T` keep their own key names (hundreds of call sites) and read values from here, so a
// brand change is made once, in this file.

export const BRAND = {
  // Accent — brand gold (logo, primary buttons, active nav/tab, spinners)
  accent:       "#DB9628",
  accentDeep:   "#9E6E16", // hover / text on gold tint
  accentSoft:   "#F4E2C2",
  accentTint:   "#FBF3E3",
  accentBorder: "#DDA64E",
  // Secondary — brand slate (neutral category colour, never an error)
  slate:        "#35495E",
  // Semantic — kept separate from the accent
  danger:       "#C20101",
  dangerSoft:   "#FBE9E7",
  dangerTint:   "#FDF4F3",
  dangerBorder: "#F2C4BF",
  success:      "#2E7D5B",
  successSoft:  "#E4F1E9",
  // Neutrals (already shared by admin, portal and adventure.asia)
  ink:    "#1F2933",
  ink2:   "#2A333E",
  ink3:   "#3A4453",
  body:   "#33363D",
  muted:  "#565E6B", // S308 v2 (tokens.css --aa-muted light): was #5A6270 (S248 AA-760, itself was #6B7380)
  muted2: "#626A78", // AA-760: AA on card / bg (was #9099A6, 2.9:1)
  bg:     "#F8F6F2",
  card:   "#FFFFFF",
  line:   "#E9E4DB",
  line2:  "#F0EBE0",
} as const;

// Fonts: AA-1199 (S300 audit Q15) self-hosts them with next/font (core/fonts.ts, whose class on <html> sets
// --font-fahkwang / --font-poppins / --font-jetbrains-mono). next/font gives each face a generated family name, so a
// plain 'Poppins' no longer matches it: these read the variable, with the family name as the fallback (an app or page
// without the variables, e.g. a Google Fonts <link>, still gets the face). A canvas or an SVG presentation attribute
// cannot read var(): resolve it first (CIS lib/fontReady.ts resolveFontFamily).
export const FONT_DISPLAY = "var(--font-fahkwang, 'Fahkwang'), var(--font-poppins, 'Poppins'), Georgia, serif"; // titles, big numbers
export const FONT_SANS    = "var(--font-poppins, 'Poppins'), var(--font-be-vietnam-pro, 'Be Vietnam Pro'), system-ui, -apple-system, sans-serif"; // UI + body; Be Vietnam Pro: the Vietnamese diacritics (fonts.ts)
export const FONT_MONO    = "var(--font-jetbrains-mono, 'JetBrains Mono'), 'IBM Plex Mono', monospace"; // IDs, codes

// Buttons are pills on adventure.asia; the primary one is uppercase with light tracking.
export const BTN_RADIUS = 999;
export const BTN_PRIMARY_TEXT: { textTransform: "uppercase"; letterSpacing: string } = {
  textTransform: "uppercase", letterSpacing: "0.06em",
};

// Served from /assets, NOT /brand: middleware.ts matches "/brand/:path*" (the internal Brand
// page) and would redirect tenants / logged-out visitors, breaking the image on the login pages.
export const LOGO_SRC = "/assets/adventure-asia-logo.png";

// AA-636: tenant-facing contact points. The portal used admin@adventureasia.com and
// adventureasia.com/contact — not Adventure Asia's domain (the contact page 404s). These are the
// ones published on adventure.asia itself (checked 25/09/2026).
export const SUPPORT_EMAIL = "info@adventure.asia";
export const SITE_URL = "https://adventure.asia/";
