// frontend/lib/kitTokensSource.test.mjs
// AA-1298: design-tokens/*.json (DTCG) is where an `--aa-*` value is defined; app/_kit/core/tokens.css carries the same
// values with their order and reasons. Run: npm run test:unit. Red here: edit frontend/design-tokens/<file>, then run
// npm run kit:tokens. Guide: docs/context/kit-tokens-source.md.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { contrastRatio, parseHex, readResolvedTokens, readSourceThemes, readSourceTokens, readThemeTokens }
  from "./contrast.mjs";
import { EXT, SOURCES, UPWARD_LINKS, colorValue, cssDeclarations, flatten, loadSources, readModel, sourceTexts,
  valueFromCss, writeCss } from "./kitTokens.mjs";

const css = readFileSync(new URL("../app/_kit/core/tokens.css", import.meta.url), "utf8");
const sources = loadSources();
const generate = (src, text = css) => writeCss(text, readModel(src));
/** A copy of the source with one change. */
const planted = (change) => {
  const copy = structuredClone(sources);
  change(copy);
  return copy;
};
const ext = (name, tier, more = {}) => ({ [EXT]: { name: `--aa-${name}`, tier, ...more } });

test("tokens.css has exactly the values of design-tokens (edit the JSON, then npm run kit:tokens)", () => {
  const { css: text, changes } = generate(sources);
  assert.deepEqual(changes.map((c) => `--aa-${c.name}: ${c.from}, the source ${c.file} has ${c.to}`), []);
  assert.ok(text === css, "byte for byte");
});

test("the source files are in their one layout, every $value made from its css text or hex", () => {
  const texts = sourceTexts(sources);
  for (const [key, { file }] of Object.entries(SOURCES)) {
    const have = readFileSync(new URL(`../design-tokens/${file}`, import.meta.url), "utf8");
    assert.ok(have === texts[key], `${file} is stale: npm run kit:tokens`);
  }
});

test("the source holds every --aa-* definition of tokens.css", () => {
  const tokens = Object.keys(SOURCES).flatMap((k) => flatten(sources[k]));
  const blocks = new Set(Object.values(SOURCES).map((s) => s.selector));
  assert.equal(tokens.length, cssDeclarations(css).filter((d) => blocks.has(d.selector)).length);
  assert.equal(new Set(cssDeclarations(css).map((d) => d.name)).size, new Set(tokens.map((t) => t.name)).size);
});

test("a changed value is written in place: one value moves, every comment and every other line stays", () => {
  const src = planted((s) => { s.light.palette.slate.$value = colorValue("#123456"); });
  const { css: text, changes } = generate(src);
  assert.deepEqual(changes.map((c) => [c.name, c.from, c.to, c.file]), [["slate", "#35495E", "#123456", "theme.light.tokens.json"]]);
  const [a, b] = [css.split("\n"), text.split("\n")];
  assert.equal(a.length, b.length);
  assert.deepEqual(b.filter((line, i) => line !== a[i]), ["  --aa-slate:         #123456;"]);
});

test("a value edited in tokens.css alone is seen, with the token and the file to edit", () => {
  const { changes } = generate(sources, css.replace("--aa-slate:         #35495E", "--aa-slate:         #000000"));
  assert.deepEqual(changes.map((c) => [c.name, c.file]), [["slate", "theme.light.tokens.json"]]);
});

test("a reference moves with the token it names, in the theme blocks", () => {
  const src = planted((s) => { s.dark.palette.green.$value = colorValue("#ABCDEF"); });
  assert.deepEqual(generate(src).changes.map((c) => c.name), ["green", "success-text"]);
});

test("a token in only one of the two files fails with its name", () => {
  const missingInJson = planted((s) => { delete s.light.palette.slate; delete s.dark.palette.slate; });
  assert.throws(() => generate(missingInJson), /--aa-slate: in the tokens\.css block .* but not in frontend\/design-tokens\/theme\.light/);
  const missingInCss = css.replace(/ {2}--aa-radius-md:.*\n/, "");
  assert.throws(() => generate(sources, missingInCss), /--aa-radius-md: in frontend\/design-tokens\/base\.tokens\.json but not in the tokens\.css block :root;/);
  assert.throws(() => generate(sources, `${css}\n.other { --aa-stray: 1px; }\n`), /--aa-stray: in the tokens\.css block \.other but not in/);
  const noOverride = planted((s) => { delete s.scale.$extensions[EXT].scopes["@media (min-width: 1024px) :root"]; });
  assert.throws(() => generate(noOverride), /--aa-text-lead: in the tokens\.css block @media \(min-width: 1024px\) :root but not/);
  assert.throws(() => generate(sources, css.replace("--aa-slate:", "--aa-red: #C20101; --aa-slate:")), /--aa-red: twice/);
});

test("light and dark must have the same names", () => {
  assert.throws(() => readModel(planted((s) => { delete s.dark.palette.slate; })), /--aa-slate: only in theme\.light\.tokens\.json/);
  assert.throws(() => readModel(planted((s) => { s.dark.role["success-text"].$value = colorValue("#5CC497"); })),
    /--aa-success-text: .*the reference differs/);
});

test("every reference resolves, without a cycle, and only to the same tier or a lower one", () => {
  assert.doesNotThrow(() => readModel(sources));
  assert.throws(() => readModel(planted((s) => { s.roles.role["fg-body"].$value = "{palette.nothing}"; })),
    /role\.fg-body: refers to \{palette\.nothing\}, which does not exist/);
  assert.throws(() => readModel(planted((s) => {
    for (const t of ["light", "dark"]) {
      s[t].palette.gold.$value = "{palette.slate}";
      s[t].palette.slate.$value = "{palette.gold}";
    }
  })), /reference cycle palette\.gold -> palette\.slate/);
  assert.throws(() => readModel(planted((s) => {
    for (const t of ["light", "dark"]) s[t].palette.gold.$value = "{role.on-accent}";
  })), /palette\.gold: a palette token refers up to role\.on-accent/);
});

test("the three roles over a sidebar colour are the only links upwards, and the list cannot go stale", () => {
  assert.deepEqual(UPWARD_LINKS, ["surface-inverse", "fg-on-inverse", "fg-on-inverse-subtle"]);
  assert.throws(() => readModel(planted((s) => { s.roles.role["surface-inverse"].$value = "{palette.ink}"; })),
    /--aa-surface-inverse: no longer refers up/);
});

test("a wrong tier, name or type, and a value that disagrees with its CSS text, each fail with the token", () => {
  const put = (group, name, node) => planted((s) => { s.light[group][name] = node; s.dark[group][name] = structuredClone(node); });
  const value = colorValue("#101010");
  assert.throws(() => readModel(put("palette", "x", { $type: "color", $value: value, $extensions: ext("x", "role") })), /palette\.x: the path must be/);
  assert.throws(() => readModel(put("palette", "x", { $type: "colour", $value: value, $extensions: ext("x", "palette") })), /unknown \$type "colour"/);
  assert.throws(() => readModel(put("palette", "text-body", { $type: "color", $value: value, $extensions: ext("text-body", "palette") })),
    /--aa-text-body: a theme-free token is also in a theme/);
  assert.throws(() => readModel(planted((s) => { s.scale.scale["text-body"].$value.value = 2; })), /scale\.text-body: \$value does not match its css text/);
  assert.throws(() => readModel(planted((s) => { s.light.palette.slate.$value.hex = "#000000"; })), /palette\.slate: \$value does not match its hex/);
});

test("one edit is enough: the generator makes $value again from the css text or the hex", () => {
  const src = planted((s) => {
    s.light.palette.slate.$value.hex = "#000000";
    s.scale.scale["text-body"].$extensions[EXT].css = "1.125rem";
  });
  const texts = sourceTexts(src);
  assert.deepEqual(JSON.parse(texts.light).palette.slate.$value, colorValue("#000000"));
  assert.deepEqual(JSON.parse(texts.scale).scale["text-body"].$value, { value: 1.125, unit: "rem" });
});

test("CSS text to DTCG value, one case per type", () => {
  assert.deepEqual(valueFromCss("color", "#FF0000"), { colorSpace: "srgb", components: [1, 0, 0], alpha: 1, hex: "#FF0000" });
  assert.deepEqual(valueFromCss("color", "rgba(255, 0, 0, 0.50)"), colorValue("#FF0000", 0.5));
  assert.equal(valueFromCss("color", "transparent").alpha, 0);
  assert.deepEqual(valueFromCss("dimension", "0"), { value: 0, unit: "px" });
  assert.deepEqual(valueFromCss("dimension", "clamp(1rem, 0.5rem + 1vw, 2rem)"), { value: 2, unit: "rem" });
  assert.deepEqual(valueFromCss("duration", "160ms"), { value: 160, unit: "ms" });
  assert.equal(valueFromCss("number", "18%"), 0.18);
  assert.deepEqual(valueFromCss("fontFamily", 'var(--font-a, "Font A"), "Font B", serif'), ["Font A", "Font B", "serif"]);
  assert.deepEqual(valueFromCss("cubicBezier", "cubic-bezier(0.4, 0, 1, 1)"), [0.4, 0, 1, 1]);
  const px = (value) => ({ value, unit: "px" });
  assert.deepEqual(valueFromCss("shadow", "inset 0 1px 0 rgba(0, 0, 0, 0.1), -2px 6px 16px -4px rgba(0, 0, 0, 0.2)"), [
    { color: colorValue("#000000", 0.1), offsetX: px(0), offsetY: px(1), blur: px(0), spread: px(0), inset: true },
    { color: colorValue("#000000", 0.2), offsetX: px(-2), offsetY: px(6), blur: px(16), spread: px(-4), inset: false }]);
  assert.throws(() => valueFromCss("dimension", "1em"), /not a value in px or rem: 1em/);
});

test("the two readers agree: every token, and so every contrast ratio, is the same from the JSON and from the CSS", () => {
  assert.deepEqual(readSourceThemes(sources), readThemeTokens(css));
  const [json, sheet] = [readSourceTokens(sources), readResolvedTokens(css)];
  assert.deepEqual(json, sheet);
  for (const theme of ["light", "dark"]) {
    const colours = Object.keys(json[theme]).filter((n) => parseHex(json[theme][n]));
    assert.ok(colours.length > 100, `${colours.length} colours in ${theme}`);
    for (const n of colours) {
      assert.equal(contrastRatio(json[theme][n], json[theme].card), contrastRatio(sheet[theme][n], sheet[theme].card), n);
    }
  }
});
