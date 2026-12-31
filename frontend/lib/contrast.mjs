// frontend/lib/contrast.mjs
// AA-994 S1b — WCAG 2.x contrast of the kit tokens (app/_kit/core/tokens.css), ported from AA-TripPlanner-Web
// lib/contrast.ts (AA-837, AA-995) when the token set moved into the kit core (root ADR 0016 decision 4).
// Pure functions; lib/tokensContrast.test.mjs uses them. The one import is the reader of the tokens source (AA-1298),
// Node only: the contrast test runs before npm ci.

import { cssValues, readModel } from "./kitTokens.mjs";

/** "#DB9628" / "#fff" → [r, g, b] 0-255; null for anything else (rgba(), var(), names). */
export function parseHex(value) {
  const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(String(value).trim());
  if (!m) return null;
  const h = m[1].length === 3 ? m[1].replace(/./g, (c) => c + c) : m[1];
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
}

function channel(c) {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
}

/** Relative luminance of an [r, g, b] colour. */
export function luminance([r, g, b]) {
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

/** Contrast ratio between two hex colours (1 to 21). */
export function contrastRatio(a, b) {
  const pa = parseHex(a);
  const pb = parseHex(b);
  if (!pa || !pb) throw new Error(`not a hex colour: ${pa ? b : a}`);
  const [hi, lo] = [luminance(pa), luminance(pb)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** "rgba(15, 20, 27, 0.7)" → [r, g, b, a]; null for anything else. */
export function parseRgba(value) {
  const m = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)$/i.exec(String(value).trim());
  if (!m) return null;
  return [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? 1 : Number(m[4])];
}

/** The opaque colour a translucent scrim gives over a solid pixel (a photo's worst case is pure white under white
 *  text), as "#rrggbb" so it can go into contrastRatio. */
export function compositeOver(scrim, under) {
  const s = parseRgba(scrim);
  const u = parseHex(under);
  if (!s || !u) throw new Error(`cannot composite ${scrim} over ${under}`);
  const a = s[3];
  const mix = [0, 1, 2].map((i) => Math.round(s[i] * a + u[i] * (1 - a)));
  return `#${mix.map((c) => c.toString(16).padStart(2, "0")).join("")}`;
}

/** The `--aa-*` custom properties of each theme block of tokens.css — `:root, [data-theme="light"] { … }` and
 *  `[data-theme="dark"] { … }` — keyed without the prefix (`--aa-ink` → "ink"). Comments are ignored. */
export function readThemeTokens(css) {
  const code = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const block = (selector) => {
    const m = selector.exec(code);
    if (!m) throw new Error(`theme block not found: ${selector}`);
    const body = code.slice(m.index + m[0].length, code.indexOf("}", m.index));
    const out = {};
    for (const d of body.matchAll(/--aa-([\w-]+)\s*:\s*([^;]+);/g)) out[d[1]] = d[2].trim();
    return out;
  };
  return {
    light: block(/\[data-theme="light"\]\s*\{/),
    dark: block(/\[data-theme="dark"\]\s*\{/),
  };
}

/** The role tier of tokens.css (AA-1227): the `:root, body, [data-theme] { … }` block, keyed without the prefix, as written
 *  (`fg-primary` → "var(--aa-ink)"). Throws when the block is missing. */
export function readRoleTokens(css) {
  const code = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const m = /:root,\s*body,\s*\[data-theme\]\s*\{/.exec(code);
  if (!m) throw new Error("role tier block not found: `:root, body, [data-theme] {`");
  const body = code.slice(m.index + m[0].length, code.indexOf("}", m.index));
  const out = {};
  for (const d of body.matchAll(/--aa-([\w-]+)\s*:\s*([^;]+);/g)) out[d[1]] = d[2].trim();
  return out;
}

/** One role value resolved against a theme's tokens: `var(--aa-x)` or `color-mix(in srgb, var(--aa-x) N%, #rrggbb)`,
 *  the only two forms the role tier uses. Throws on anything else, so a new form gets a resolver before it ships. */
export function resolveRole(expr, theme) {
  const ref = (name) => {
    const v = theme[name];
    if (!v) throw new Error(`role refers to a token missing from the theme: --aa-${name}`);
    return v;
  };
  let m = /^var\(--aa-([\w-]+)\)$/.exec(expr);
  if (m) return ref(m[1]);
  m = /^color-mix\(in srgb,\s*var\(--aa-([\w-]+)\)\s+(\d+(?:\.\d+)?)%,\s*(#[0-9a-fA-F]{6})\)$/.exec(expr);
  if (m) {
    const [a, b, pct] = [parseHex(ref(m[1])), parseHex(m[3]), Number(m[2]) / 100];
    if (!a) throw new Error(`color-mix of a non-hex token: --aa-${m[1]}`);
    return `#${a.map((c, i) => Math.round(c * pct + b[i] * (1 - pct)).toString(16).padStart(2, "0")).join("")}`;
  }
  throw new Error(`role form not understood: ${expr}`);
}

/** The role tier resolved in each theme and added to it (a role name never shadows a theme token). */
function withRoles(themes, roles) {
  for (const theme of Object.values(themes)) {
    for (const [name, expr] of Object.entries(roles)) {
      if (name in theme) throw new Error(`role --aa-${name} is also a theme token`);
      theme[name] = resolveRole(expr, theme);
    }
  }
  return themes;
}

/** readThemeTokens plus the role tier resolved in each theme. */
export function readResolvedTokens(css) {
  return withRoles(readThemeTokens(css), readRoleTokens(css));
}

// ── AA-1298: the same maps read from the tokens source (kitTokens.mjs loadSources()) ────────────────────────────
// lib/kitTokensSource.test.mjs holds the two readers equal, so a pair has one ratio whichever file it is read from.

/** readThemeTokens over the source files. */
export function readSourceThemes(sources) {
  const model = readModel(sources);
  return { light: cssValues(model, "light"), dark: cssValues(model, "dark") };
}

/** readResolvedTokens over the source files. */
export function readSourceTokens(sources) {
  return withRoles(readSourceThemes(sources), cssValues(readModel(sources), "roles"));
}

// ── AA-1232: colour difference for the chart palette ────────────────────────────────────────────────────────────

const toLinear = (c) => {
  const s = c / 255;
  return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
};

/** CIELAB (D65) of a linear-light [r, g, b] (0 to 1). */
function labOfLinear([r, g, b]) {
  const f = (t) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
  const X = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047);
  const Y = f(0.2126 * r + 0.7152 * g + 0.0722 * b);
  const Z = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883);
  return [116 * Y - 16, 500 * (X - Y), 200 * (Y - Z)];
}

/** Machado, Oliveira and Fernandes (2009) full-severity matrices, applied to linear RGB. */
const CVD = {
  protan: [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
  deutan: [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]],
  tritan: [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.3039]],
};
export const CVD_KINDS = Object.keys(CVD);

/** CIELAB of a hex colour, seen with normal vision or with one colour-vision deficiency ("protan", "deutan", "tritan"). */
export function labOf(hex, cvd = null) {
  const p = parseHex(hex);
  if (!p) throw new Error(`not a hex colour: ${hex}`);
  let rgb = p.map(toLinear);
  if (cvd) {
    const m = CVD[cvd];
    if (!m) throw new Error(`unknown colour-vision deficiency: ${cvd}`);
    rgb = m.map((row) => Math.min(1, Math.max(0, row[0] * rgb[0] + row[1] * rgb[1] + row[2] * rgb[2])));
  }
  return labOfLinear(rgb);
}

/** CIEDE2000 colour difference of two CIELAB colours (about 2: barely seen; 10 and more: clearly two colours). */
export function deltaE2000([L1, a1, b1], [L2, a2, b2]) {
  const rad = Math.PI / 180;
  const C1 = Math.hypot(a1, b1);
  const C2 = Math.hypot(a2, b2);
  const Cb7 = ((C1 + C2) / 2) ** 7;
  const G = 0.5 * (1 - Math.sqrt(Cb7 / (Cb7 + 25 ** 7)));
  const a1p = (1 + G) * a1;
  const a2p = (1 + G) * a2;
  const C1p = Math.hypot(a1p, b1);
  const C2p = Math.hypot(a2p, b2);
  const hue = (b, a) => {
    const h = Math.atan2(b, a) / rad;
    return h < 0 ? h + 360 : h;
  };
  const h1p = hue(b1, a1p);
  const h2p = hue(b2, a2p);
  let dh = h2p - h1p;
  if (C1p * C2p === 0) dh = 0;
  else if (dh > 180) dh -= 360;
  else if (dh < -180) dh += 360;
  const dL = L2 - L1;
  const dC = C2p - C1p;
  const dH = 2 * Math.sqrt(C1p * C2p) * Math.sin((dh * rad) / 2);
  const Lb = (L1 + L2) / 2;
  const Cbp = (C1p + C2p) / 2;
  let hb = h1p + h2p;
  if (C1p * C2p !== 0) hb = Math.abs(h1p - h2p) > 180 ? (h1p + h2p + 360) / 2 : (h1p + h2p) / 2;
  const T = 1 - 0.17 * Math.cos((hb - 30) * rad) + 0.24 * Math.cos(2 * hb * rad) + 0.32 * Math.cos((3 * hb + 6) * rad)
    - 0.2 * Math.cos((4 * hb - 63) * rad);
  const dTheta = 30 * Math.exp(-(((hb - 275) / 25) ** 2));
  const RC = 2 * Math.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7));
  const SL = 1 + (0.015 * (Lb - 50) ** 2) / Math.sqrt(20 + (Lb - 50) ** 2);
  const SC = 1 + 0.045 * Cbp;
  const SH = 1 + 0.015 * Cbp * T;
  const RT = -Math.sin(2 * dTheta * rad) * RC;
  return Math.sqrt((dL / SL) ** 2 + (dC / SC) ** 2 + (dH / SH) ** 2 + RT * (dC / SC) * (dH / SH));
}
