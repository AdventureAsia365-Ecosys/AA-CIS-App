// frontend/lib/kitTokensFigma.test.mjs
// AA-1298: design-tokens/figma/ holds only what the Figma variables import takes, and says what it leaves out.
// Run: npm run test:unit. Red on "stale": npm run kit:tokens.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { parseHex, readSourceTokens } from "./contrast.mjs";
import { aliasPath, colorValue, flatten, loadSources } from "./kitTokens.mjs";
import { FIGMA_FILES, FIGMA_README, figmaExport, figmaReadme, figmaTexts } from "./kitTokensFigma.mjs";

const read = (path) => readFileSync(new URL(`../design-tokens/${path}`, import.meta.url), "utf8");
const sources = loadSources();
const { docs, leftOut } = figmaExport(sources);
/** { "role/fg-primary": { $type, $value } }, the names as Figma writes them. */
const variables = (doc) => Object.fromEntries(Object.entries(doc).flatMap(([group, tokens]) =>
  Object.entries(tokens).map(([name, token]) => [`${group}/${name}`, token])));

test("the committed Figma files and README are current (npm run kit:tokens)", () => {
  for (const [path, text] of Object.entries(figmaTexts(sources, read(FIGMA_README)))) assert.ok(read(path) === text, `${path} is stale`);
});

test("both theme files have the same names, types and references, and share no name with the scale", () => {
  const [light, dark, scale] = [docs.light, docs.dark, docs.scale].map(variables);
  const shape = (v) => Object.entries(v).map(([n, t]) => [n, t.$type, aliasPath(t.$value)]);
  assert.deepEqual(shape(light), shape(dark));
  assert.deepEqual(Object.keys(scale).filter((n) => n in light), []);
});

test("only types, units and forms the import takes", () => {
  for (const [key, doc] of Object.entries(docs)) {
    const all = variables(doc);
    for (const [name, { $type, $value }] of Object.entries(all)) {
      const at = `${FIGMA_FILES[key]} ${name}`;
      const ref = aliasPath($value);
      if (ref) assert.equal(all[ref.replace(".", "/")]?.$type, $type, `${at}: the reference is in the same file`);
      else if ($type === "color") {
        assert.equal($value.colorSpace, "srgb", at);
        assert.ok(parseHex($value.hex) && $value.components.length === 3, at);
      } else if ($type === "dimension") assert.ok($value.unit === "px" && Number.isFinite($value.value), at);
      else if ($type === "duration") assert.ok($value.unit === "s" && $value.value < 1, at);
      else if ($type === "fontFamily") assert.ok(typeof $value === "string" && !/[",]/.test($value), at);
      else assert.ok($type === "number" && typeof $value === "number", at);
    }
  }
});

test("no name appears twice after Figma's normalising, whatever the case", () => {
  for (const doc of Object.values(docs)) {
    const names = Object.keys(variables(doc)).map((n) => n.toLowerCase());
    assert.equal(new Set(names).size, names.length);
    for (const n of names) assert.match(n, /^(palette|role|component|scale)\/[a-z0-9_-]+$/);
  }
});

test("exported and left out together are every token, and the README lists what is left out", () => {
  const count = (key) => flatten(sources[key]).length;
  const exported = Object.keys(variables(docs.light)).length + Object.keys(variables(docs.scale)).length;
  assert.equal(exported + leftOut.length, count("light") + count("roles") + count("scale"));
  const readme = read(FIGMA_README);
  for (const { name, reason } of leftOut) assert.ok(readme.includes(`| \`--aa-${name}\` | ${reason} |`), name);
  assert.throws(() => figmaReadme("no markers", { docs, leftOut }), /markers are missing/);
});

test("values are converted: rem to px, ms to s, a stack to its first family, a mix to its colour in each theme", () => {
  const scale = variables(docs.scale);
  assert.deepEqual(scale["scale/type-small"].$value, { value: 13, unit: "px" });
  assert.deepEqual(scale["scale/dur-fast"].$value, { value: 0.16, unit: "s" });
  assert.deepEqual(["sans", "display", "mono"].map((f) => scale[`scale/font-${f}`].$value), ["Poppins", "Fahkwang", "JetBrains Mono"]);
  const resolved = readSourceTokens(sources);
  for (const theme of ["light", "dark"]) {
    const v = variables(docs[theme]);
    assert.deepEqual(v["role/fill-accent-hover"].$value, colorValue(resolved[theme]["fill-accent-hover"].toUpperCase()));
    assert.equal(v["role/fg-primary"].$value, "{palette.ink}");
  }
});
