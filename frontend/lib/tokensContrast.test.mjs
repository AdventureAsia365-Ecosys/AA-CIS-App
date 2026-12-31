// frontend/lib/tokensContrast.test.mjs
// AA-994 S1b (root ADR 0016 decision 4; plan guard G15): every text / background pair the kit renders meets WCAG AA
// (4.5:1, the kit's text is small) in BOTH themes of the one shared token set, app/_kit/core/tokens.css. A token PR
// that drops a checked pair under its threshold fails Frontend Build. Ported from AA-TripPlanner-Web
// lib/contrast.test.ts (AA-837, AA-995), extended with the CIS AA-760 / S248 pairs and the kit Badge tones.
// Run: npm run test:unit (CI: Frontend Build, "Kit core self-check" step).

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  CVD_KINDS, compositeOver, contrastRatio, deltaE2000, labOf, parseHex, parseRgba, readRoleTokens, readSourceTokens,
} from "./contrast.mjs";
import { loadSources } from "./kitTokens.mjs";

const css = readFileSync(new URL("../app/_kit/core/tokens.css", import.meta.url), "utf8");
// The values come from the tokens source, design-tokens/*.json (AA-1298; kitTokensSource.test.mjs holds tokens.css equal
// to it): the theme tokens plus the role tier (AA-1227) resolved in each theme. The tests on the CSS form read `css`.
const themes = readSourceTokens(loadSources());
const round = (x) => Math.round(x * 100) / 100;

// [text token, background token], without the --aa- prefix.
const PAIRS = [
  // Primary text on every surface (TripPlanner planner pairs + CIS table header / line2 rows).
  ["ink", "card"], ["ink", "bg"], ["ink", "accent-tint"], ["ink", "neutral-bg"], ["ink", "line"], ["ink", "line2"],
  ["ink2", "card"], ["ink3", "card"],
  ["body", "card"], ["body", "bg"], ["body", "line2"],
  // Secondary text (AA-760, S248): muted and muted2 on card, page bg, the line2 tint and the neutral pill.
  ["muted", "card"], ["muted", "bg"], ["muted", "line2"], ["muted", "neutral-bg"], ["muted", "accent-tint"],
  ["muted2", "card"], ["muted2", "bg"], ["muted2", "line2"], ["muted2", "neutral-bg"],
  // Gold text (links, active tab, accent Badge) — AA-812 D6 / AA-760.
  ["accent-deep", "card"], ["accent-deep", "bg"], ["accent-deep", "accent-tint"], ["accent-deep", "accent-soft"],
  ["accent-deep", "neutral-bg"],
  // Labels on the gold primary button, badge and avatar dots: never white on gold (AA-760).
  ["on-accent", "accent"],
  // Inverted pills.
  ["bg", "ink"], ["card", "ink"],
  // Kit Badge tones (primitives.tsx TONE) and the same colours as plain text.
  ["neutral-fg", "neutral-bg"], ["neutral-fg2", "neutral-bg"],
  ["red", "card"], ["red", "bg"], ["red", "red-soft"], ["red", "red-tint"],
  ["green", "card"], ["green", "bg"], ["green", "green-soft"],
  ["kit-amber", "card"], ["kit-amber", "bg"], ["kit-amber", "kit-amber-soft"],
  ["info", "card"], ["info", "info-soft"],
  ["purple", "card"], ["purple", "purple-soft"],
  ["slate", "card"],
  // Status pills and links of the admin `A` object.
  ["blue-link", "card"], ["green-deep", "card"], ["amber-strong", "card"], ["amber-deep", "amber-bg"],
  ["green-darkest", "green-bg"],
  // Dark panels (toast, the sidebar that is dark in both themes).
  ["on-dark", "toast-bg"], ["side-text", "side-bg"], ["side-title", "side-bg"], ["side-text2", "side-bg"],
  // AA-1199 (S300 audit Q4): the sidebar group titles use side-text2 (side-text3 was 3.21:1 at 9.5 px); the folded
  // group that holds the current page shows its title in the accent.
  ["accent", "side-bg"],
  // AA-1199 Dev axe: side-text2 on the sidebar's panel band (CRM agency line), and count badges on a solid red.
  ["side-text2", "side-panel"], ["on-danger", "red"],
  // S308 visual refresh v2 (direction A+). Text on the new surfaces: the shell canvas (surface-page, which --aa-bg
  // becomes inside an app shell), the sunken table header band, a raised dialog or popover, the landing header band.
  ...["ink", "body", "muted", "muted2", "accent-deep", "red", "green", "kit-amber", "info", "purple", "neutral-fg",
    "danger-text"].flatMap((fg) => [[fg, "surface-page"], [fg, "surface-raised"]]),
  ["ink", "surface-sunken"], ["muted", "surface-sunken"], ["muted2", "surface-sunken"], ["body", "surface-sunken"],
  ["ink", "band-top"], ["body", "band-top"], ["muted", "band-top"], ["accent-deep", "band-top"],
  // The status chip (Badge.tsx TONE): text on its soft fill and on card, every tone.
  ["success-text", "success-soft"], ["success-text", "card"], ["warning-text", "warning-soft"], ["warning-text", "card"],
  ["danger-text", "danger-soft"], ["danger-text", "card"], ["info-text", "info-soft"], ["info-text", "card"],
  ["discovery-text", "discovery-soft"], ["discovery-text", "card"], ["neutral-text", "neutral-bg"],
  ["neutral-text", "card"],
  // The navy sidebar gradient (both stops) and its active item label.
  ["side-text", "side-bg-2"], ["side-text2", "side-bg-2"], ["side-title", "side-bg-2"], ["accent", "side-bg-2"],
  ["side-active-text", "side-bg"], ["side-active-text", "side-bg-2"],
  // AA-1227 role tier (tokens.css "Role tier"): the text roles on every surface role, the gold text on the gold tints,
  // the inverse text on the inverse surface (both sidebar stops and its panel band), the label on the brand fill.
  ...["fg-primary", "fg-body", "fg-subtle", "fg-link", "fg-accent"].flatMap((fg) =>
    ["surface-card", "surface-page", "surface-sunken", "surface-raised", "band-top", "bg"].map((bg) => [fg, bg])),
  ["fg-accent", "accent-tint"], ["fg-accent", "accent-soft"],
  ...["fg-on-inverse", "fg-on-inverse-subtle"].flatMap((fg) =>
    ["surface-inverse", "side-bg-2", "side-panel"].map((bg) => [fg, bg])),
  ["on-accent", "fill-accent"], ["on-accent", "fill-accent-hover"],
];

// Non-text pairs (WCAG 1.4.11 / 2.4.13, 3:1): the kit focus ring (Buttons.tsx FOCUS, accent-deep) on every surface a
// focusable kit control sits on, and the kit Switch track (on = green, off = muted2) against the page and its knob
// (card colour). AA-994 review: the ring was --aa-accent (2.5:1 on light card) and the off track --aa-line (1.25:1).
// [foreground token, background token].
const NON_TEXT_PAIRS = [
  // AA-1199 (S300 audit Q5): the two-tone focus ring. The ink outline shows on every light surface, the gold halo on the
  // dark sidebar (where the outline does not).
  ["focus-ring", "card"], ["focus-ring", "bg"], ["focus-ring", "accent-tint"], ["focus-ring", "line2"],
  ["focus-ring", "red-soft"], ["focus-ring", "neutral-bg"], ["focus-halo", "side-bg"], ["focus-halo", "side-panel"],
  ["accent-deep", "card"], ["accent-deep", "bg"], ["accent-deep", "accent-tint"], ["accent-deep", "line2"],
  ["accent-deep", "red-soft"],
  ["green", "card"], ["green", "bg"], ["muted2", "card"], ["muted2", "bg"],
  ["card", "green"], ["card", "muted2"],
  // S308 v2: a form control border on every surface a field sits on (WCAG 1.4.11).
  ["border-input", "card"], ["border-input", "surface-page"], ["border-input", "surface-sunken"],
  ["border-input", "surface-raised"],
];

// Text over a photo: the worst case is a pure-white pixel under the scrim (AA-812 D6, AA-995).
const SCRIM_PAIRS = [
  ["#FFFFFF", "scrim", 4.5], // duration pills, photo captions
];

test("contrast helpers match known WCAG values", () => {
  assert.equal(round(contrastRatio("#000000", "#ffffff")), 21);
  assert.equal(round(contrastRatio("#DB9628", "#FFFFFF")), 2.5); // the old white label on the gold button
  assert.equal(round(contrastRatio("#9E6E16", "#FBF3E3")), 4.05); // the old accent-deep on accent-tint
  assert.equal(round(contrastRatio("#6B7380", "#F8F6F2")), 4.43); // the old light muted on the page background
  assert.equal(parseHex("rgba(0,0,0,0.5)"), null);
  assert.deepEqual(parseRgba("rgba(15, 20, 27, 0.68)"), [15, 20, 27, 0.68]);
  assert.equal(compositeOver("rgba(0, 0, 0, 0.5)", "#FFFFFF"), "#808080");
  // TripPlanner's original .55 scrim is not AA-safe for white text (S252): about 4.2:1.
  assert.ok(contrastRatio("#FFFFFF", compositeOver("rgba(15, 20, 27, 0.55)", "#FFFFFF")) < 4.5);
});

test("both theme blocks define the same tokens (a token missing in dark would silently keep its light value)", () => {
  const light = Object.keys(themes.light).sort();
  const dark = Object.keys(themes.dark).sort();
  assert.ok(light.length > 80, `light block parsed: ${light.length} tokens`);
  assert.deepEqual(light.filter((k) => !(k in themes.dark)), []);
  assert.deepEqual(dark.filter((k) => !(k in themes.light)), []);
});

for (const theme of ["light", "dark"]) {
  test(`every checked text pair meets WCAG AA (4.5:1) in the ${theme} theme`, () => {
    const t = themes[theme];
    const failures = PAIRS.map(([fg, bg]) => {
      assert.ok(t[fg] && t[bg], `token missing in ${theme}: --aa-${t[fg] ? bg : fg}`);
      return { pair: `--aa-${fg} ${t[fg]} on --aa-${bg} ${t[bg]}`, ratio: round(contrastRatio(t[fg], t[bg])) };
    }).filter((r) => r.ratio < 4.5);
    assert.deepEqual(failures, []);
  });

  test(`focus ring and switch pairs meet the 3:1 non-text contrast in the ${theme} theme`, () => {
    const t = themes[theme];
    const failures = NON_TEXT_PAIRS.map(([fg, bg]) => {
      assert.ok(t[fg] && t[bg], `token missing in ${theme}: --aa-${t[fg] ? bg : fg}`);
      return { pair: `--aa-${fg} ${t[fg]} on --aa-${bg} ${t[bg]}`, ratio: round(contrastRatio(t[fg], t[bg])) };
    }).filter((r) => r.ratio < 3);
    assert.deepEqual(failures, []);
  });

  test(`text on the photo scrim is readable over a white pixel in the ${theme} theme`, () => {
    const t = themes[theme];
    const failures = SCRIM_PAIRS.map(([fg, scrim, min]) => {
      assert.ok(t[scrim] && parseRgba(t[scrim]), `scrim missing or not rgba in ${theme}: ${scrim}`);
      const text = fg.startsWith("#") ? fg : t[fg];
      return { pair: `${fg} on ${scrim}`, ratio: round(contrastRatio(text, compositeOver(t[scrim], "#FFFFFF"))), min };
    }).filter((r) => r.ratio < r.min);
    assert.deepEqual(failures, []);
  });

  test(`muted2 stays the quieter tone and the hero fallback is dark in the ${theme} theme`, () => {
    const t = themes[theme];
    assert.ok(contrastRatio(t.muted, t.card) >= contrastRatio(t.muted2, t.card), "muted2 must not outshine muted");
    assert.ok(contrastRatio("#FFFFFF", t["hero-bg"]) >= 4.5, "white hero text on --aa-hero-bg");
  });
}

// CIE76 colour difference (the eye tells two colours apart from about 10; 2 to 3 is the same colour).
function deltaE76(a, b) {
  const lab = (hex) => {
    const [r, g, b2] = parseHex(hex).map((c) => {
      const x = c / 255;
      return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
    });
    const f = (t) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
    const X = f((0.4124 * r + 0.3576 * g + 0.1805 * b2) / 0.95047);
    const Y = f(0.2126 * r + 0.7152 * g + 0.0722 * b2);
    const Z = f((0.0193 * r + 0.1192 * g + 0.9505 * b2) / 1.08883);
    return [116 * Y - 16, 500 * (X - Y), 200 * (Y - Z)];
  };
  const [p, q] = [lab(a), lab(b)];
  return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
}

for (const theme of ["light", "dark"]) {
  test(`S308 v2: warning never drifts back to the brand gold, and the status roles equal the legacy tones (${theme})`, () => {
    const t = themes[theme];
    // The S308 visual audit: warning text against the gold text was dE76 3.1 (one brown-gold for both).
    assert.ok(deltaE76(t["kit-amber"], t["accent-deep"]) >= 15,
      `warning ${t["kit-amber"]} vs accent-deep ${t["accent-deep"]}: dE76 ${deltaE76(t["kit-amber"], t["accent-deep"]).toFixed(1)}`);
    assert.ok(deltaE76(t["kit-amber-soft"], t["accent-tint"]) >= 5 || theme === "dark", "warning fill vs accent tint");
    for (const [role, legacy] of [["success-text", "green"], ["success-soft", "green-soft"], ["warning-text", "kit-amber"],
      ["warning-soft", "kit-amber-soft"], ["info-text", "info"], ["discovery-text", "purple"],
      ["discovery-soft", "purple-soft"], ["neutral-text", "neutral-fg"]]) {
      assert.equal(t[role].toLowerCase(), t[legacy].toLowerCase(), `--aa-${role} = --aa-${legacy}`);
    }
  });
}

// S308 review: the composited pairs a plain token pair cannot express. The primary button is a gradient of the accent
// (Buttons.tsx PRIMARY_FILL: the top mixed towards white by --aa-btn-lift, the bottom towards black by --aa-btn-sink),
// so its label is checked on both stops; the sidebar's active item is the accent at 18 % (Sidebar.tsx navItemLook)
// over both stops of the navy sidebar gradient.
const mixHex = (a, b, pct) => {
  const [p, q] = [parseHex(a), parseHex(b)];
  return `#${p.map((c, i) => Math.round(c * (1 - pct / 100) + q[i] * (pct / 100)).toString(16).padStart(2, "0")).join("")}`;
};
const ACTIVE_TINT = 18;

for (const theme of ["light", "dark"]) {
  test(`S308 v2: on-accent reads on both gradient stops of the primary button and the sidebar active tint (${theme})`, () => {
    const t = themes[theme];
    const pct = (name) => Number(/^(\d+(?:\.\d+)?)%$/.exec(t[name])?.[1] ?? NaN);
    assert.ok(pct("btn-lift") >= 0 && pct("btn-sink") >= 0, "the gradient amounts are percentages");
    const stops = { top: mixHex(t.accent, "#FFFFFF", pct("btn-lift")), bottom: mixHex(t.accent, "#000000", pct("btn-sink")) };
    const fails = [];
    for (const [name, stop] of Object.entries(stops)) {
      const ratio = round(contrastRatio(t["on-accent"], stop));
      if (ratio < 4.5) fails.push(`on-accent ${t["on-accent"]} on the ${name} stop ${stop}: ${ratio}`);
    }
    const [r, g, b] = parseHex(t.accent);
    for (const side of ["side-bg", "side-bg-2"]) {
      const tint = compositeOver(`rgba(${r}, ${g}, ${b}, ${ACTIVE_TINT / 100})`, t[side]);
      const ratio = round(contrastRatio(t["side-active-text"], tint));
      if (ratio < 4.5) fails.push(`side-active-text on the active tint over ${side} (${tint}): ${ratio}`);
    }
    assert.deepEqual(fails, []);
  });
}

test("S308 v2: the checked active tint is the one the CIS sidebar draws", () => {
  const sidebar = readFileSync(new URL("../app/_kit/Sidebar.tsx", import.meta.url), "utf8");
  assert.match(sidebar, new RegExp(`background: alpha\\(K\\.accent, ${ACTIVE_TINT}\\), color: K\\.sideActiveText`));
});

test("S308 v2: inside an app shell --aa-bg is the surface-page canvas; outside it keeps its value", () => {
  const code = css.replace(/\/\*[\s\S]*?\*\//g, "");
  assert.match(code, /\[data-kit-shell="frame"\]\s*\{\s*--aa-bg:\s*var\(--aa-surface-page\);\s*\}/);
  assert.equal(themes.light.bg, "#F8F6F2", "TripPlanner's public pages keep the cream page");
});

// S308 review (visual refresh v2): the shell canvas (surface-page) is one step darker than --aa-bg, so a few legacy
// strong tones that read on the card no longer read on the canvas. They are card-only: text on a card, a raised
// surface or a pill, never on the page canvas (page text uses the role / status tokens checked on surface-page above).
// Any other text token checked on the card must also read on the canvas, so a new card-only tone is a deliberate entry.
const CARD_ONLY_TEXT = ["amber-strong", "amber-orange", "blue-deep"];
// Indicator fills (a dot, a bar, a KPI tone edge) at 3:1 on the card only; on the canvas, the sunken band or the header
// band they are under 3:1, so they are not drawn there as the only cue (the KPI edge and the band stripe sit on card).
const CARD_ONLY_INDICATOR = ["green-strong", "warning-solid", "amber-orange2"];

for (const theme of ["light", "dark"]) {
  test(`S308 v2: text tokens that read on the card read on the shell canvas, except the card-only ones (${theme})`, () => {
    const t = themes[theme];
    for (const fg of CARD_ONLY_TEXT) {
      for (const bg of ["card", "surface-raised"]) assert.ok(contrastRatio(t[fg], t[bg]) >= 4.5, `${fg} on ${bg}`);
    }
    const onCard = [...new Set(PAIRS.filter(([, bg]) => bg === "card").map(([fg]) => fg))];
    const fails = onCard.filter((fg) => !CARD_ONLY_TEXT.includes(fg))
      .filter((fg) => contrastRatio(t[fg], t["surface-page"]) < 4.5)
      .map((fg) => `${fg} ${round(contrastRatio(t[fg], t["surface-page"]))}`);
    assert.deepEqual(fails, []);
    for (const fg of CARD_ONLY_INDICATOR) assert.ok(contrastRatio(t[fg], t.card) >= 3, `${fg} on card (3:1)`);
  });
}

test("S308 v2: the DataTable search box and page-size select draw the 3:1 input border and a focus ring", () => {
  const table = readFileSync(new URL("../app/_kit/core/DataTable.tsx", import.meta.url), "utf8");
  const rows = readFileSync(new URL("../app/_kit/core/dataTableRows.tsx", import.meta.url), "utf8");
  // AA-1236: the footer (page-size select) moved to dataTablePager.tsx.
  const pager = readFileSync(new URL("../app/_kit/core/dataTablePager.tsx", import.meta.url), "utf8");
  assert.match(table, /\{\.\.\.TABLE_SEARCH_PROPS\}\s*style=\{\{[^}]*border: `1px solid \$\{K\.borderInput\}`/);
  assert.match(pager, /data-kit-page-size=""[\s\S]{0,400}?border: `1px solid \$\{K\.borderInput\}`/);
  assert.match(rows, /\[data-kit-table-search\]:focus\{border-color:\$\{K\.accentDeep\} !important;box-shadow:0 0 0 1px/);
  assert.match(rows, /className: "aa-kit-filter-control"/, "focus.css leaves its outline to the kit ring");
});

test("the font tokens use the next/font variable with the brand family as fallback", () => {
  for (const [name, family] of [["sans", "Poppins"], ["display", "Fahkwang"], ["mono", "JetBrains Mono"]]) {
    assert.match(css, new RegExp(`--aa-font-${name}:\\s*var\\(--font-[\\w-]+, "${family}"\\)`), name);
  }
  // S308 (AA-1231): the Vietnamese letters Poppins lacks come from Be Vietnam Pro, right after it.
  assert.match(css, /--aa-font-sans:\s*var\(--font-poppins, "Poppins"\), var\(--font-be-vietnam-pro, "Be Vietnam Pro"\),/);
});

test("the kit focus rule (core/focus.css): zero specificity, the two-tone ring on controls, outline only on fields", () => {
  const focus = readFileSync(new URL("../app/_kit/core/focus.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  assert.match(focus, /:where\(a\[href\], button, summary, \[tabindex\]:not\(\[tabindex="-1"\]\)\):focus-visible \{[^}]*outline: 2px solid var\(--aa-focus-ring\);[^}]*box-shadow: 0 0 0 2px var\(--aa-focus-halo\);/);
  assert.match(focus, /:where\(input, select, textarea, \[contenteditable="true"\]\):not\(\.aa-kit-control, \.aa-kit-filter-control\):focus-visible \{[^}]*outline: 2px solid var\(--aa-focus-ring\);[^}]*\}/);
  assert.ok(!/input[^{]*\{[^}]*box-shadow/.test(focus.split(":where(input")[1] ?? ""), "no halo glow on form fields");
  assert.ok(!css.includes(":focus-visible"), "tokens.css stays tokens only (the rule is focus.css, imported in a low layer)");
  const globals = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
  assert.match(globals, /@import "\.\/_kit\/core\/focus\.css" layer\(base\);/, "CIS imports it in Tailwind's base layer");
});

// AA-1227 (S300 UI audit 5.4, P1-01): the role tier. Each role is one theme token (or the hover step of the fill), so
// it can never drift from the value the pages already draw; the table is the audit's, with the S308 v2 values.
const ROLE_TABLE = {
  "surface-card": "var(--aa-card)",
  "surface-inverse": "var(--aa-side-bg)",
  "fg-primary": "var(--aa-ink)",
  "fg-body": "var(--aa-body)",
  "fg-subtle": "var(--aa-muted)",
  "fg-link": "var(--aa-blue-link)",
  "fg-accent": "var(--aa-accent-deep)",
  "fg-on-inverse": "var(--aa-side-text)",
  "fg-on-inverse-subtle": "var(--aa-side-text2)",
  "fill-accent": "var(--aa-accent)",
  "fill-accent-hover": "color-mix(in srgb, var(--aa-accent) 90%, #000000)",
  // AA-1232 chart chrome (S300 audit 6.6): gridline, axis line, labels, the tooltip panel and its text.
  "chart-grid": "var(--aa-line2)",
  "chart-axis": "var(--aa-border-input)",
  "chart-label": "var(--aa-muted)",
  "chart-tooltip-bg": "var(--aa-side-bg)",
  "chart-tooltip-fg": "var(--aa-on-dark)",
};

test("AA-1227: the role tier maps each role to its theme token, on the root, on body and on every theme scope", () => {
  assert.deepEqual(readRoleTokens(css), ROLE_TABLE);
  const code = css.replace(/\/\*[\s\S]*?\*\//g, "");
  // body as well as the root: a tenant theme overrides the accent family on body (core/brandTheme.ts), and a var() is
  // resolved where it is declared, so a root-only fg-accent / fill-accent would keep AA gold on a tenant's page.
  // [data-theme] too: a subtree that pins its own theme (Booking's sign-in frame, Partner's legal page pinned light)
  // must re-resolve every role against its own theme tokens, not inherit the outer theme's resolved value.
  assert.match(code, /:root,\s*body,\s*\[data-theme\]\s*\{[^}]*--aa-fg-primary:[^}]*--aa-fg-accent:/);
  // The role block is the only rule that sets a role: a theme block setting one would shadow it in that theme.
  const roleRules = [...code.matchAll(/([^{}]+)\{([^}]*)\}/g)].filter(([, , body]) => /--aa-fg-primary\s*:/.test(body));
  assert.equal(roleRules.length, 1, "exactly one rule declares the roles");
  assert.equal(roleRules[0][1].replace(/\s+/g, " ").trim(), ":root, body, [data-theme]");
  const brandTheme = readFileSync(new URL("../app/_kit/core/brandTheme.ts", import.meta.url), "utf8");
  assert.match(brandTheme, /html\[data-theme=light\] body\{/, "tenant themes still override on body");
  // `--aa-text-*` is the expressive type scale (sizes): a colour role must not take that prefix.
  for (const name of Object.keys(ROLE_TABLE)) assert.ok(!name.startsWith("text-"), name);
  assert.match(code, /--aa-text-body:\s*1rem;/, "the type scale keeps --aa-text-body");
});

for (const theme of ["light", "dark"]) {
  test(`AA-1227: gold is a fill, never a text role, and the fill hover is the darker step (${theme})`, () => {
    const t = themes[theme];
    for (const fg of Object.keys(ROLE_TABLE).filter((n) => n.startsWith("fg-"))) {
      assert.notEqual(t[fg].toLowerCase(), t.accent.toLowerCase(), `--aa-${fg} must not be the brand gold`);
    }
    assert.equal(t["fill-accent"], t.accent);
    assert.ok(contrastRatio(t["fill-accent-hover"], "#000000") < contrastRatio(t["fill-accent"], "#000000"),
      `hover ${t["fill-accent-hover"]} is darker than the fill ${t["fill-accent"]}`);
    // The S300 audit's light hover was #C4841D; the derived step stays within a hair of it (dE76 < 3).
    if (theme === "light") assert.ok(deltaE76(t["fill-accent-hover"], "#C4841D") < 3, t["fill-accent-hover"]);
  });
}

// ── AA-1232: the chart tokens (S300 UI audit 6.6, "Data-visualisation palette (validated)") ─────────────────────────

const CHART_SLOTS = [1, 2, 3, 4, 5, 6, 7, 8].map((i) => `chart-${i}`);
// The validated palette of the audit, slot order fixed (the order keeps neighbours apart). A change here is a palette
// change: re-run the checks below and say why in the pull request.
const AUDIT_PALETTE = {
  light: ["#2B6CB0", "#B57A12", "#D0577E", "#3C8A2E", "#6A4FC9", "#008C7E", "#C2532D", "#9B3FB0"],
  dark: ["#4F8FDB", "#C98C26", "#E2709C", "#4FAF3C", "#8F7AE8", "#1FA898", "#E06B42", "#BC6DD0"],
};
// Every surface a chart is drawn on.
const CHART_SURFACES = ["card", "bg", "surface-page", "surface-sunken", "surface-raised"];
// Thresholds (CIEDE2000, Machado 2009 full-severity simulation): neighbours with normal vision, neighbours with each
// colour-vision deficiency, and every pair of the first CHART_PAIRS_MAX slots (all-pairs charts: scatter, map).
const MIN_DE_NORMAL = 15;
const MIN_DE_CVD = 7.5;
const PAIRS_MAX = 3;

test("deltaE2000 matches the reference data (Sharma, Wu and Dalal 2005, pair 1)", () => {
  assert.equal(Math.round(deltaE2000([50, 2.6772, -79.7751], [50, 0, -82.7485]) * 10000) / 10000, 2.0425);
  assert.equal(deltaE2000(labOf("#2B6CB0"), labOf("#2B6CB0")), 0);
  assert.ok(deltaE2000(labOf("#FF0000", "deutan"), labOf("#00A000", "deutan")) < deltaE2000(labOf("#FF0000"), labOf("#00A000")),
    "red and green move closer for a deuteranope");
});

for (const theme of ["light", "dark"]) {
  test(`the chart series slots are the audit's validated palette in its order (${theme})`, () => {
    const t = themes[theme];
    assert.deepEqual(CHART_SLOTS.map((k) => (t[k] ?? "").toUpperCase()), AUDIT_PALETTE[theme]);
  });

  test(`every chart slot is 3:1 or more on every chart surface (WCAG 1.4.11) in the ${theme} theme`, () => {
    const t = themes[theme];
    const failures = CHART_SLOTS.flatMap((fg) => CHART_SURFACES.map((bg) => ({
      pair: `--aa-${fg} ${t[fg]} on --aa-${bg} ${t[bg]}`, ratio: round(contrastRatio(t[fg], t[bg])),
    }))).filter((r) => r.ratio < 3);
    assert.deepEqual(failures, []);
  });

  test(`neighbouring chart slots stay apart, with normal vision and each colour-vision deficiency (${theme})`, () => {
    const t = themes[theme];
    const failures = [];
    for (let i = 0; i + 1 < CHART_SLOTS.length; i++) {
      const [a, b] = [t[CHART_SLOTS[i]], t[CHART_SLOTS[i + 1]]];
      const normal = deltaE2000(labOf(a), labOf(b));
      if (normal < MIN_DE_NORMAL) failures.push(`slots ${i + 1}/${i + 2} normal ${normal.toFixed(1)}`);
      for (const cvd of CVD_KINDS) {
        const d = deltaE2000(labOf(a, cvd), labOf(b, cvd));
        if (d < MIN_DE_CVD) failures.push(`slots ${i + 1}/${i + 2} ${cvd} ${d.toFixed(1)}`);
      }
    }
    for (let i = 0; i < PAIRS_MAX; i++) {
      for (let j = i + 1; j < PAIRS_MAX; j++) {
        const [a, b] = [t[CHART_SLOTS[i]], t[CHART_SLOTS[j]]];
        for (const cvd of [null, ...CVD_KINDS]) {
          const d = deltaE2000(labOf(a, cvd), labOf(b, cvd));
          if (d < MIN_DE_CVD) failures.push(`all-pairs slots ${i + 1}/${j + 1} ${cvd ?? "normal"} ${d.toFixed(1)}`);
        }
      }
    }
    assert.deepEqual(failures, []);
  });

  test(`the chart chrome reads on its surfaces (${theme})`, () => {
    const t = themes[theme];
    const checks = [
      ...CHART_SURFACES.map((bg) => ["chart-label", bg, 4.5]),
      ["chart-tooltip-fg", "chart-tooltip-bg", 4.5],
      ...["card", "surface-page", "surface-raised"].map((bg) => ["chart-axis", bg, 3]),
    ];
    const failures = checks.map(([fg, bg, min]) => {
      assert.ok(t[fg] && t[bg], `token missing in ${theme}: --aa-${t[fg] ? bg : fg}`);
      return { pair: `--aa-${fg} ${t[fg]} on --aa-${bg} ${t[bg]}`, ratio: round(contrastRatio(t[fg], t[bg])), min };
    }).filter((r) => r.ratio < r.min);
    assert.deepEqual(failures, []);
    // The gridline is quiet on purpose (not a 3:1 graphic), but never invisible.
    assert.ok(contrastRatio(t["chart-grid"], t.card) > 1.05, `grid ${t["chart-grid"]} on card`);
  });
}

test("no chart slot is the brand gold or a status colour (gold is 2.50:1 on white; status has its own roles)", () => {
  for (const theme of ["light", "dark"]) {
    const t = themes[theme];
    const reserved = ["accent", "success-solid", "warning-solid", "danger-solid"].map((k) => t[k].toUpperCase());
    for (const k of CHART_SLOTS) assert.ok(!reserved.includes(t[k].toUpperCase()), `${theme} --aa-${k}`);
  }
});
