// frontend/lib/kitScale.test.mjs
// AA-1201 (S300 UI audit M1 / P1-02 / P1-03): one type, spacing and radius scale. tokens.css defines the scales;
// tokens.ts names them for the kit and page code (TYPE / LEADING / TEXT, SPACE / space(), RADIUS). These tests keep the
// two files equal, check the values the audit agreed (productive 12/13/14/16/20/24/28, spacing on a 4 px base, one
// radius table, the fluid --aa-text-h2), and keep the kit core itself on the scale: no raw font size in a core
// component, and the raw spacing literals left in core (off-scale values such as 6 / 10 / 14 px) may only shrink.
// Run: npm run test:unit (needs node_modules: typescript, eslint, @typescript-eslint/parser).

import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import tsParser from "@typescript-eslint/parser";
import { Linter } from "eslint";
import ts from "typescript";

import { plugin } from "../app/_kit/core/eslint-kit.mjs";

const CORE = fileURLToPath(new URL("../app/_kit/core/", import.meta.url));
const css = readFileSync(join(CORE, "tokens.css"), "utf8");

/** The raw value of a custom property in tokens.css (first definition), or undefined. */
function cssVar(name) {
  const escaped = name.replace(/[.*+?^${}()|[\]\\-]/g, "\\$&");
  const m = css.match(new RegExp(`(?:^|[\\s;])${escaped}\\s*:\\s*([^;]+);`));
  return m ? m[1].trim() : undefined;
}
/** px of a CSS length ("0.875rem" -> 14, "8px" -> 8, "0" -> 0). */
function px(value) {
  if (value === "0") return 0;
  const m = /^(-?\d*\.?\d+)(px|rem)$/.exec(value);
  assert.ok(m, `not a px/rem length: ${value}`);
  return m[2] === "rem" ? Number(m[1]) * 16 : Number(m[1]);
}
/** The CSS variable a `var(--x)` string points at. */
const varName = (v) => /^var\((--[\w-]+)\)$/.exec(v)?.[1];

// tokens.ts imports ./brand without an extension (bundler style), so Node cannot load it as is: transpile both files
// into a scratch folder and import the result.
const scratch = mkdtempSync(join(tmpdir(), "kit-scale-"));
after(() => rmSync(scratch, { recursive: true, force: true }));
for (const f of ["brand", "tokens"]) {
  const src = readFileSync(join(CORE, `${f}.ts`), "utf8");
  const out = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } });
  writeFileSync(join(scratch, `${f}.mjs`), out.outputText.replace(/from "\.\/brand"/g, 'from "./brand.mjs"'));
}
const tokens = await import(pathToFileURL(join(scratch, "tokens.mjs")).href);

test("productive type scale: TYPE / LEADING point at --aa-type-* / --aa-leading-* with the agreed sizes", () => {
  const want = { caption: [12, 16], small: [13, 18], body: [14, 20], h3: [16, 24], h2: [20, 28], h1: [24, 32], metric: [30, 36] };
  assert.deepEqual(Object.keys(tokens.TYPE), Object.keys(want));
  for (const [step, [size, line]] of Object.entries(want)) {
    assert.equal(varName(tokens.TYPE[step]), `--aa-type-${step}`);
    assert.equal(varName(tokens.LEADING[step]), `--aa-leading-${step}`);
    assert.equal(px(cssVar(`--aa-type-${step}`)), size, `${step} size`);
    assert.equal(px(cssVar(`--aa-leading-${step}`)), line, `${step} line height`);
    assert.deepEqual(tokens.TEXT[step], { fontSize: tokens.TYPE[step], lineHeight: tokens.LEADING[step] });
  }
  // 12 px is the floor: no step below it.
  assert.ok(Object.keys(want).every((s) => px(cssVar(`--aa-type-${s}`)) >= 12));
});

test("expressive scale keeps its fluid steps and gains --aa-text-h2 (22 -> 30 px)", () => {
  assert.equal(cssVar("--aa-text-h2"), "clamp(1.375rem, 1.2rem + 0.8vw, 1.875rem)");
  for (const n of ["display", "h1", "h3", "lead", "body", "small", "caption", "kicker"]) {
    assert.ok(cssVar(`--aa-text-${n}`), `--aa-text-${n} still defined (TripPlanner reads it)`);
  }
});

test("spacing scale: 4 px base, every step defined, SPACE names and space() resolve to it", () => {
  const steps = { 0: 0, 0.5: 2, 1: 4, 2: 8, 3: 12, 4: 16, 5: 20, 6: 24, 7: 32, 8: 40, 9: 48, 10: 64, 11: 96 };
  assert.deepEqual(Object.fromEntries(Object.entries(tokens.SPACE_STEPS)), Object.fromEntries(Object.entries(steps)));
  for (const [step, value] of Object.entries(steps)) {
    const name = varName(tokens.space(Number(step)));
    assert.equal(name, `--aa-space-${step.replace(".", "_")}`);
    assert.equal(px(cssVar(name)), value, `${name}`);
  }
  const named = { "2xs": 2, xs: 4, sm: 8, md: 12, lg: 16, xl: 24, "2xl": 32, "3xl": 40, "4xl": 48, "5xl": 64, "6xl": 96 };
  assert.deepEqual(Object.keys(tokens.SPACE), Object.keys(named));
  for (const [k, value] of Object.entries(named)) assert.equal(px(cssVar(varName(tokens.SPACE[k]))), value, `SPACE.${k}`);
  assert.equal(tokens.SPACE.xl, tokens.space(6), "SPACE.xl is 24 (was 22, off the grid)");
});

test("negative steps, hairline and the frame inset (AA-1288): page code never types those lengths", () => {
  for (const [step, value] of Object.entries({ 0.5: 2, 1: 4, 2: 8, 3: 12, 4: 16 })) {
    const v = tokens.negSpace(Number(step));
    assert.equal(v, `calc(-1 * ${tokens.space(Number(step))})`);
    assert.equal(px(cssVar(/var\((--[\w-]+)\)/.exec(v)[1])), value, `negSpace(${step}) is -${value} px`);
  }
  assert.equal(varName(tokens.HAIRLINE), "--aa-hairline");
  assert.equal(px(cssVar("--aa-hairline")), 1);
  assert.equal(tokens.NEG_HAIRLINE, "calc(-1 * var(--aa-hairline))");
  assert.equal(varName(tokens.FRAME_INSET), "--aa-frame-inset");
  assert.equal(px(cssVar("--aa-frame-inset")), 36, "the PageFrame inset stays 36 px (not snapped to 32)");
  assert.equal(tokens.FRAME_PADDING, "28px var(--aa-frame-inset) 56px");
  // PageFrame reads the same token, so a split-page band and the frame cannot drift apart.
  const frame = readFileSync(join(CORE, "PageFrame.tsx"), "utf8");
  assert.match(frame, /padding: FRAME_PADDING/);
  assert.equal((frame.match(/\$\{FRAME_INSET\}/g) ?? []).length, 2, "PageFrameHeader + PageFrameBody use FRAME_INSET");
  assert.doesNotMatch(frame, /["`][^"`\n]*\b36px\b[^"`\n]*["`]/, "no raw 36px inset left in a PageFrame style string");
});

test("one radius table: RADIUS (px numbers) equals --aa-radius-*", () => {
  assert.deepEqual({ ...tokens.RADIUS }, { sm: 6, md: 8, lg: 12, xl: 16, "2xl": 24, pill: 999 });
  for (const [k, value] of Object.entries(tokens.RADIUS)) assert.equal(px(cssVar(`--aa-radius-${k}`)), value, `radius ${k}`);
});

// ── the kit core on the scale ─────────────────────────────────────────────────────────────────────────────────────

/** Raw spacing literals still in the kit core components (off-scale 1 / 3 / 5 / 6 / 7 / 9 / 10 / 14 / 18 / 22 px and
 *  mixed shorthands). Lower it when a change removes some; it may never grow. */
const CORE_RAW_SPACING_MAX = 120;

function lintCore() {
  const linter = new Linter({ configType: "flat" });
  const config = [{
    files: ["**/*.tsx"],
    languageOptions: { parser: tsParser, parserOptions: { ecmaFeatures: { jsx: true } } },
    plugins: { "aa-kit": plugin },
    rules: { "aa-kit/no-raw-font-size": "error", "aa-kit/no-raw-spacing": "error" },
  }];
  const out = { "aa-kit/no-raw-font-size": [], "aa-kit/no-raw-spacing": [] };
  for (const f of readdirSync(CORE).filter((n) => n.endsWith(".tsx"))) {
    for (const m of linter.verify(readFileSync(join(CORE, f), "utf8"), config, { filename: join(CORE, f) })) {
      if (m.fatal) throw new Error(`${f}:${m.line} parse error: ${m.message}`);
      // Inline disables of rules this linter does not load (react-hooks/…) come back as messages too: skip them.
      if (m.ruleId in out) out[m.ruleId].push(`${f}:${m.line}`);
    }
  }
  return out;
}
test("kit core components use the type scale: no raw font size left", () => {
  assert.deepEqual(lintCore()["aa-kit/no-raw-font-size"], []);
});

test("kit core raw spacing literals only shrink", () => {
  const n = lintCore()["aa-kit/no-raw-spacing"].length;
  assert.ok(n <= CORE_RAW_SPACING_MAX, `raw spacing in kit core grew to ${n} (max ${CORE_RAW_SPACING_MAX}): use SPACE / space()`);
});
