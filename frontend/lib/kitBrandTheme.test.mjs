// frontend/lib/kitBrandTheme.test.mjs
// AA-1038 R5 slice 3 — the runtime brand-token layer (app/_kit/core/brandTheme.ts, root ADR 0016 amendment): a tenant
// theme (kit token -> #rrggbb) becomes one CSS block over the `--aa-*` variables of tokens.css. Run: npm run test:unit.
//
// Checks: the kit values brandTheme.ts checks against equal the tokens source; only the accent family is themable and only
// hex values count; a readable tenant accent is applied with a picked label colour; a pair under its WCAG threshold
// drops the tenant's token (the kit value comes back); the dark theme takes the accent only when it keeps 3:1 on the
// dark card; the CSS block has no quote, angle bracket or ampersand (it renders as <style> text) and is empty for no
// theme; the file is in the tokens profile (TripPlanner gets it with tokens.css) and imports nothing.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { BRAND_PAIRS, BRAND_TOKENS, BUTTON_FILL_MIX, KIT_DARK_CARD, KIT_LIGHT, NEUTRAL_TENANT_THEME, brandThemeCss,
  buttonFill, contrast, mixHex, onColour, resolveBrandTheme, tenantTheme } from "../app/_kit/core/brandTheme.ts";
import { TOKENS_PROFILE } from "../app/_kit/core/check-kit-copy.mjs";
import { readSourceThemes } from "./contrast.mjs";
import { loadSources } from "./kitTokens.mjs";

// The kit values, from the tokens source (AA-1298; kitTokensSource.test.mjs holds tokens.css equal to it).
const themes = readSourceThemes(loadSources());

test("the kit values brandTheme.ts checks against are the tokens source's", () => {
  for (const [token, value] of Object.entries(KIT_LIGHT)) {
    assert.equal(themes.light[token].toLowerCase(), value, token);
  }
  assert.equal(themes.dark.card.toLowerCase(), KIT_DARK_CARD);
  for (const token of BRAND_TOKENS) assert.ok(token in themes.light, `${token} is a kit token`);
});

test("the kit defaults themselves pass every brand pair", () => {
  for (const [fg, bg, min] of BRAND_PAIRS) {
    assert.ok(contrast(KIT_LIGHT[fg], KIT_LIGHT[bg]) >= min, `${fg} on ${bg}`);
  }
});

test("only the accent family and hex values count", () => {
  const r = resolveBrandTheme({ accent: "#1D4E89", ink: "#000000", "accent-deep": "navy", card: "#ff0000" });
  assert.deepEqual(Object.keys(r.light).sort(), ["accent", "on-accent"]);
  assert.equal(r.light.accent, "#1d4e89");
  assert.deepEqual(r.dropped.map((d) => [d.token, d.reason]).sort(), [
    ["accent-deep", "not_a_colour"], ["card", "not_themable"], ["ink", "not_themable"]]);
  for (const bad of [null, [], "theme", 3, {}]) assert.equal(brandThemeCss(bad), "");
});

test("a readable accent gets a label colour that reads on it", () => {
  const dark = resolveBrandTheme({ accent: "#1d4e89" });
  assert.equal(dark.light["on-accent"], "#ffffff");
  const light = resolveBrandTheme({ accent: "#f2c94c" });
  assert.equal(light.light["on-accent"], "#1a1206");
  assert.equal(onColour("#000000"), "#ffffff");
});

test("a pair under its threshold drops the tenant's token", () => {
  // A pale accent-deep is unreadable as text on the card: dropped, the kit value comes back.
  const r = resolveBrandTheme({ accent: "#1d4e89", "accent-deep": "#f0f0f0" });
  assert.equal(r.light["accent-deep"], undefined);
  assert.ok(r.dropped.some((d) => d.token === "accent-deep" && d.reason.startsWith("contrast_")));
  // A pale accent-tint behind the kit's gold text: the tint is dropped (accent-deep on accent-tint).
  const tint = resolveBrandTheme({ "accent-tint": "#5a4a2a" });
  assert.equal(tint.light["accent-tint"], undefined);
  // A label the tenant set that does not read on its accent is replaced by the picked one; the accent stays.
  const label = resolveBrandTheme({ accent: "#1d4e89", "on-accent": "#203040" });
  assert.equal(label.light["on-accent"], "#ffffff");
  assert.equal(label.light.accent, "#1d4e89");
  assert.ok(label.dropped.some((d) => d.token === "on-accent"));
});

// S308 review (visual refresh v2): inside an app shell --aa-bg is the darker surface-page canvas, so an accent-deep
// checked only against bg could draw crumbs, links and secondary buttons under 4.5:1 there.
test("accent-deep is checked on the app shell canvas (surface-page), not only on bg", () => {
  assert.ok(BRAND_PAIRS.some(([fg, bg, min]) => fg === "accent-deep" && bg === "surface-page" && min === 4.5));
  const blue = { accent: "#0066ee", "accent-deep": "#0066ee", "accent-soft": "#ffffff", "accent-tint": "#ffffff" };
  assert.ok(contrast(blue["accent-deep"], KIT_LIGHT.bg) >= 4.5, "passes on bg (4.70)");
  assert.ok(contrast(blue["accent-deep"], KIT_LIGHT["surface-page"]) < 4.5, "fails on the shell canvas (4.24)");
  const r = resolveBrandTheme(blue);
  assert.equal(r.light["accent-deep"], undefined);
  assert.ok(r.dropped.some((d) => d.token === "accent-deep" && d.reason === "contrast_accent-deep_on_surface-page"));
  // Sweep: no accent-deep the layer accepts reads under 4.5:1 on any light surface the kit draws it on.
  const surfaces = ["card", "bg", "surface-page", "surface-sunken", "band-top"].map((t) => themes.light[t].toLowerCase());
  for (let r8 = 0; r8 < 256; r8 += 17) for (let g8 = 0; g8 < 256; g8 += 17) for (let b8 = 0; b8 < 256; b8 += 17) {
    const deep = `#${[r8, g8, b8].map((c) => c.toString(16).padStart(2, "0")).join("")}`;
    const kept = resolveBrandTheme({ "accent-deep": deep, "accent-soft": "#ffffff", "accent-tint": "#ffffff" });
    if (kept.light["accent-deep"] !== deep) continue;
    for (const bg of surfaces) assert.ok(contrast(deep, bg) >= 4.5, `${deep} on ${bg}`);
  }
});

test("the dark theme takes the accent only when it keeps 3:1 on the dark card", () => {
  const bright = resolveBrandTheme({ accent: "#e07a1f" });
  assert.equal(bright.dark.accent, "#e07a1f");
  assert.ok(contrast(bright.dark["on-accent"], bright.dark.accent) >= 4.5);
  const navy = resolveBrandTheme({ accent: "#1d4e89" });
  assert.deepEqual(navy.dark, {});
});

test("the CSS block is safe <style> text and wins over tokens.css", () => {
  const out = brandThemeCss({ accent: "#e07a1f", "accent-soft": "#fde7d2", "accent-tint": "#fff6ee" });
  assert.match(out, /^html:not\(\[data-theme\]\) body,html\[data-theme=light\] body\{--aa-accent:#e07a1f;/);
  assert.match(out, /html\[data-theme=dark\] body\{--aa-accent:#e07a1f;--aa-on-accent:#[0-9a-f]{6};\}$/);
  assert.doesNotMatch(out, /["'<>&]/);
});

// S300 UI audit X-2: a tenant without a usable accent wore the kit's gold, which is Adventure Asia's brand.
test("a tenant without a usable accent gets the neutral slate family, never the kit's gold", () => {
  const surfaces = new Set([KIT_LIGHT.card, KIT_LIGHT.bg, KIT_LIGHT["surface-page"]]);
  const golds = new Set(Object.values(KIT_LIGHT).filter((v) => !surfaces.has(v)));
  for (const token of BRAND_TOKENS) {
    assert.ok(token in NEUTRAL_TENANT_THEME, `${token} is set`);
    assert.ok(!golds.has(NEUTRAL_TENANT_THEME[token]), `${token} is not a kit gold`);
  }
  const value = (t) => NEUTRAL_TENANT_THEME[t] ?? KIT_LIGHT[t];
  for (const [fg, bg, min] of BRAND_PAIRS) assert.ok(contrast(value(fg), value(bg)) >= min, `${fg} on ${bg}`);
  const r = resolveBrandTheme(NEUTRAL_TENANT_THEME);
  assert.deepEqual(r.dropped, []);
  assert.deepEqual(r.light, { ...NEUTRAL_TENANT_THEME });
  for (const none of [null, undefined, {}, [], "theme", { accent: "teal" }, { "accent-deep": "#14485a" }]) {
    assert.equal(tenantTheme(none), NEUTRAL_TENANT_THEME, JSON.stringify(none));
  }
  const teal = { accent: "#1f6f8b" };
  assert.equal(tenantTheme(teal), teal);
  assert.match(brandThemeCss(tenantTheme({})), /--aa-accent:#35495e;/);
});

// S308 review (visual refresh v2): the primary button is a gradient of the accent, so the label must read on both
// stops, not only on the flat accent. Common tenant accents with a white label (5.17:1 on flat #2563eb) fell to 3.76:1
// on a top mixed 18 % towards white; the gradient now moves away from the label (buttonFill).
const TENANT_ACCENTS = ["#2563eb", "#1d70b8", "#0f7b6c", "#0e7490", "#1d4e89", "#1f6f8b", "#e07a1f", "#f2c94c",
  "#db9628", "#7c3aed", "#b42318", "#35495e", "#5b8def", "#16a34a"];

/** The two gradient stops a theme block gives: the amounts it writes, else the kit's (tokens.css). */
function stopsFrom(block, accent) {
  const lift = Number(/--aa-btn-lift:(\d+)%/.exec(block)?.[1] ?? BUTTON_FILL_MIX);
  const sink = Number(/--aa-btn-sink:(\d+)%/.exec(block)?.[1] ?? 0);
  return [mixHex(accent, "#ffffff", lift), mixHex(accent, "#000000", sink)];
}

test("the kit's gradient amounts are tokens.css's, in both themes", () => {
  for (const theme of ["light", "dark"]) {
    assert.equal(themes[theme]["btn-lift"], `${BUTTON_FILL_MIX}%`, theme);
    assert.equal(themes[theme]["btn-sink"], "0%", theme);
  }
  assert.deepEqual(buttonFill(KIT_LIGHT.accent, KIT_LIGHT["on-accent"]), { lift: BUTTON_FILL_MIX, sink: 0 });
  assert.equal(mixHex("#db9628", "#ffffff", 18), "#e1a94f");
});

test("the label reads (4.5:1) on both stops of the primary button gradient, every tenant accent, light and dark", () => {
  const failures = [];
  for (const accent of TENANT_ACCENTS) {
    const css = brandThemeCss({ accent });
    const r = resolveBrandTheme({ accent });
    const light = /html\[data-theme=light\] body\{([^}]*)\}/.exec(css)?.[1] ?? "";
    const dark = /html\[data-theme=dark\] body\{([^}]*)\}/.exec(css)?.[1] ?? "";
    for (const [theme, block, values] of [["light", light, r.light], ["dark", dark, r.dark]]) {
      if (!values.accent) continue;
      for (const stop of [values.accent, ...stopsFrom(block, values.accent)]) {
        const ratio = contrast(values["on-accent"], stop);
        if (ratio < 4.5) failures.push(`${theme} ${values["on-accent"]} on ${stop} (accent ${accent}): ${ratio.toFixed(2)}`);
      }
    }
  }
  assert.deepEqual(failures, []);
});

test("a white label flips the gradient (the bottom darkens); a dark label keeps the kit's lighter top", () => {
  const blue = brandThemeCss({ accent: "#2563eb" });
  assert.match(blue, /html\[data-theme=light\] body\{[^}]*--aa-on-accent:#ffffff;--aa-btn-lift:0%;--aa-btn-sink:18%;\}/);
  const slate = brandThemeCss(NEUTRAL_TENANT_THEME);
  assert.match(slate, /--aa-btn-lift:0%;--aa-btn-sink:18%;/);
  const gold = brandThemeCss({ accent: "#f2c94c" });
  assert.doesNotMatch(gold, /--aa-btn-/);
  // The dark block flips too when its accent carries a white label (#2563eb keeps 3.14:1 on the dark card).
  assert.match(blue, /html\[data-theme=dark\] body\{--aa-accent:#2563eb;--aa-on-accent:#ffffff;--aa-btn-lift:0%;--aa-btn-sink:18%;\}$/);
  assert.doesNotMatch(blue, /["'<>&]/);
});

test("brandTheme.ts is a tokens-profile file and imports nothing", () => {
  assert.ok(TOKENS_PROFILE.includes("brandTheme.ts"));
  const src = readFileSync(new URL("../app/_kit/core/brandTheme.ts", import.meta.url), "utf8");
  assert.doesNotMatch(src, /^\s*import\s/m);
  assert.ok(src.startsWith("// UI kit core (root ADR 0016)."));
});
