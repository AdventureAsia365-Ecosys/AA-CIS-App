// frontend/lib/kitScaleCodemod.test.mjs
// AA-1288 (S300 UI audit M1 / L1): the kit scale codemod (scripts/kit-scale-codemod.mjs) that moves raw font sizes and
// spacing in CIS page code onto TYPE / SPACE / space(). These tests pin what it rewrites (on-scale values, the audit's
// snaps), what it must leave alone (off-scale spacing, non-style JSX attributes such as a chart tick, invalid unitless
// strings, em), how it imports the names, and that a second run changes nothing. The last test keeps the CIS admin shell
// (app/_kit outside core, exempt from the page lint) on the scale: its raw literals may only shrink. Slice 2 adds the
// reviewed --off-scale mode (nearest step, a tie to the smaller step) and --svg (SVG presentation attributes).
// Run: npm run test:unit (needs node_modules: eslint, @typescript-eslint/parser).

import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import tsParser from "@typescript-eslint/parser";
import { Linter } from "eslint";

import { plugin } from "../app/_kit/core/eslint-kit.mjs";
import {
  FONT_SNAP, FONT_STEPS, SPACE_EXPR, codemodRule, fontExpr, nearestStep, spaceExpr, tokenPx,
} from "../scripts/kit-scale-codemod.mjs";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const KIT = join(FRONTEND, "app/_kit");
const PAGE = join(FRONTEND, "app/admin/demo-area/DemoCard.tsx");

/** Run the codemod rule (with fixes) over `code` as if it were the file `filename`. */
function run(code, { filename = PAGE, snap = true, offScale = false, svg = false } = {}) {
  const linter = new Linter({ configType: "flat" });
  const config = [{
    files: ["**/*.{ts,tsx}"],
    languageOptions: { parser: tsParser, parserOptions: { ecmaFeatures: { jsx: true } } },
    plugins: { codemod: { rules: { scale: codemodRule } } },
    rules: { "codemod/scale": ["error", { snap, offScale, svg, kitDir: KIT, stats: false }] },
  }];
  const out = linter.verifyAndFix(code, config, { filename });
  const fatal = out.messages.find((m) => m.fatal);
  assert.equal(fatal, undefined, fatal?.message);
  return out.output;
}

test("mapping tables: the productive steps, the audit snaps, the spacing names", () => {
  assert.deepEqual(FONT_STEPS, { 12: "caption", 13: "small", 14: "body", 16: "h3", 20: "h2", 24: "h1", 28: "metric" });
  // S300 audit M1: half steps to the nearest step, labels under 12 px up to the floor. 15 / 17 / 18 px are not snapped.
  assert.equal(fontExpr(12.5), "TYPE.small");
  assert.equal(fontExpr(13.5), "TYPE.body");
  assert.equal(fontExpr(10), "TYPE.caption");
  assert.equal(fontExpr(11.5), "TYPE.caption");
  for (const px of [8, 9, 15, 17, 18, 22, 26]) assert.equal(fontExpr(px), null, `${px} px is left for a reviewed slice`);
  assert.equal(fontExpr(11, false), null, "--no-snap: only on-scale sizes");
  assert.ok(Object.keys(FONT_SNAP).every((px) => Number(px) < 14));
  assert.deepEqual(Object.keys(SPACE_EXPR).map(Number), [2, 4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 96]);
  assert.equal(tokenPx("0.75rem"), 12);
  assert.equal(tokenPx("8px"), 8);
  assert.equal(tokenPx("1em"), null);
});

test("on-scale and snapped font sizes become TYPE steps; the barrel import gains the names", () => {
  const src = [
    'import { K } from "../../_kit";',
    "export const a = { fontSize: 13, color: K.ink };",
    'export const b = { fontSize: "12.5px" };',
    "export const c = { fontSize: 11 };",
    "export const d = { fontSize: 15 };",
    "",
  ].join("\n");
  assert.equal(run(src), [
    'import { K, TYPE } from "../../_kit";',
    "export const a = { fontSize: TYPE.small, color: K.ink };",
    "export const b = { fontSize: TYPE.small };",
    "export const c = { fontSize: TYPE.caption };",
    "export const d = { fontSize: 15 };",
    "",
  ].join("\n"));
  assert.match(run(src, { snap: false }), /fontSize: "12\.5px"[\s\S]*fontSize: 11 /);
});

test("spacing: on-scale numbers and shorthands become SPACE / space(); off-scale stays", () => {
  const src = [
    'import { K } from "../../_kit";',
    'export const s = { padding: "8px 12px", margin: "0 auto 16px", gap: 20, paddingTop: 6, marginLeft: "10px 12px" };',
    "",
  ].join("\n");
  assert.equal(run(src).split("\n")[1],
    'export const s = { padding: `${SPACE.sm} ${SPACE.md}`, margin: `0 auto ${SPACE.lg}`, gap: space(5), paddingTop: 6, marginLeft: "10px 12px" };');
  assert.match(run(src).split("\n")[0], /import \{ K, SPACE, space \} from "\.\.\/\.\.\/_kit";/);
});

test("conditional values convert only when every raw branch has a token", () => {
  const src = [
    'import { K } from "../../_kit";',
    "export const f = (dense: boolean) => ({ gap: dense ? 4 : 8, padding: dense ? 6 : 8, fontSize: dense ? 12 : K.x });",
    "",
  ].join("\n");
  assert.equal(run(src).split("\n")[1],
    "export const f = (dense: boolean) => ({ gap: dense ? SPACE.xs : SPACE.sm, padding: dense ? 6 : 8, fontSize: dense ? TYPE.caption : K.x });");
});

test("left alone: chart attributes, unitless strings, em, negatives, arithmetic, templates with expressions", () => {
  const src = [
    'import { K } from "../../_kit";',
    "export const C = () => <YAxis tick={{ fontSize: 11 }} margin={{ top: 4 }} />;",
    'export const x = { fontSize: "13", padding: "8", marginTop: "1em", marginLeft: -8, gap: 4 * 2, padding2: 8 };',
    "export const y = (n: number) => ({ padding: `${n}px 12px` });",
    "",
  ].join("\n");
  assert.equal(run(src), src);
});

test("style attributes of a chart (wrapperStyle, contentStyle) are CSS and do convert", () => {
  const src = [
    'import { K } from "../../_kit";',
    "export const C = () => <Legend wrapperStyle={{ fontSize: 12 }} />;",
    "",
  ].join("\n");
  assert.match(run(src), /wrapperStyle=\{\{ fontSize: TYPE\.caption \}\}/);
});

test("a file without a barrel import gets one (relative path); a shell file imports core/tokens", () => {
  const page = ['"use client";', "", 'import React from "react";', "export const s = { padding: 12 };", ""].join("\n");
  assert.equal(run(page), ['"use client";', "", 'import React from "react";',
    'import { SPACE } from "../../_kit";', "export const s = { padding: SPACE.md };", ""].join("\n"));
  const shell = ['import { K } from "./core/tokens";', "export const s = { fontSize: 14, color: K.ink };", ""].join("\n");
  assert.equal(run(shell, { filename: join(KIT, "DemoShell.tsx") }).split("\n")[0], 'import { K, TYPE } from "./core/tokens";');
  // A page that imports kit core modules only (no barrel) adds to, or gets, a core/tokens import.
  const core = ['import { K } from "../../_kit/core/tokens";', "export const s = { fontSize: 14, color: K.ink };", ""].join("\n");
  assert.equal(run(core).split("\n")[0], 'import { K, TYPE } from "../../_kit/core/tokens";');
  const coreI18n = ['import { useT } from "../../_kit/core/useI18n";', "export const s = { gap: 4, t: useT };", ""].join("\n");
  assert.equal(run(coreI18n).split("\n")[1], 'import { SPACE } from "../../_kit/core/tokens";');
  // No import and no directive: the new import goes below the file header, above the first statement's doc comment.
  const bare = ["// header", "", "/** Doc. */", "export const s = { gap: 8 };", ""].join("\n");
  assert.equal(run(bare), ["// header", "", 'import { SPACE } from "../../_kit";', "", "/** Doc. */",
    "export const s = { gap: SPACE.sm };", ""].join("\n"));
});

test("a file with its own TYPE / SPACE, or a shadowing local, is not rewritten there", () => {
  const own = ['import { K } from "../../_kit";', "const TYPE = { a: 1 };", "export const s = { fontSize: 13, t: TYPE.a, c: K.ink };", ""].join("\n");
  assert.equal(run(own), own);
  const shadow = ['import { K } from "../../_kit";',
    "export function f(space: number) { return { padding: 20, gap: 8, c: K.ink, space }; }", ""].join("\n");
  assert.equal(run(shadow).split("\n")[1], "export function f(space: number) { return { padding: 20, gap: SPACE.sm, c: K.ink, space }; }");
});

test("idempotent: a second run changes nothing", () => {
  const src = ['import { K } from "../../_kit";', 'export const s = { padding: "4px 8px", fontSize: 10.5, c: K.ink };', ""].join("\n");
  const once = run(src);
  assert.notEqual(once, src);
  assert.equal(run(once), once);
});

// ── slice 2: the reviewed off-scale mode and SVG attributes ───────────────────────────────────────────────────────

test("off-scale snap: nearest step, a tie goes to the smaller step, never to 0, fonts clamp to 12..28", () => {
  assert.equal(nearestStep(6, [4, 8]), 4);
  assert.equal(nearestStep(7, [4, 8]), 8);
  const space = (px) => spaceExpr(px, true);
  assert.deepEqual([1, 3, 5, 6, 7, 9, 10, 11, 14, 18, 22, 26, 28, 30, 60].map(space), [
    'SPACE["2xs"]', 'SPACE["2xs"]', "SPACE.xs", "SPACE.xs", "SPACE.sm", "SPACE.sm", "SPACE.sm", "SPACE.md", "SPACE.md",
    "SPACE.lg", "space(5)", "SPACE.xl", "SPACE.xl", 'SPACE["2xl"]', 'SPACE["5xl"]',
  ]);
  assert.equal(spaceExpr(6), null, "default mode: on-scale only");
  assert.equal(spaceExpr(36, true), null, "36 px is the kit frame inset: never snapped");
  assert.equal(run('import { K } from "../../_kit";\nexport const s = { padding: isPhone ? "12px 16px" : "14px 36px", c: K.ink };\n',
    { offScale: true }).split("\n")[1], 'export const s = { padding: isPhone ? "12px 16px" : "14px 36px", c: K.ink };',
    "a frame-aligned shorthand stays whole (both branches)");
  assert.equal(spaceExpr(0, true), null, "0 is not a spacing token");
  const font = (px) => fontExpr(px, true, true);
  assert.deepEqual([9, 11, 12.5, 13.5, 14.5, 15, 17, 18, 22, 26, 36].map(font), [
    "TYPE.caption", "TYPE.caption", "TYPE.small", "TYPE.body", "TYPE.body", "TYPE.body", "TYPE.h3", "TYPE.h3", "TYPE.h2",
    "TYPE.h1", "TYPE.metric",
  ]);
});

test("--off-scale rewrites off-scale spacing and font sizes; negatives, em and charts stay", () => {
  const src = [
    'import { K } from "../../_kit";',
    'export const s = { padding: "6px 10px", gap: 14, margin: "0 1px", fontSize: 15, marginTop: -6, marginLeft: "1em" };',
    "export const f = (p: boolean) => ({ padding: p ? 4 : \"6px 10px\", fontSize: p ? 18 : 22, c: K.ink });",
    "export const C = () => <YAxis tick={{ fontSize: 10 }} />;",
    "",
  ].join("\n");
  const out = run(src, { offScale: true }).split("\n");
  assert.equal(out[0], 'import { K, SPACE, TYPE } from "../../_kit";');
  assert.equal(out[1],
    'export const s = { padding: `${SPACE.xs} ${SPACE.sm}`, gap: SPACE.md, margin: `0 ${SPACE["2xs"]}`, fontSize: TYPE.body, marginTop: -6, marginLeft: "1em" };');
  assert.equal(out[2], "export const f = (p: boolean) => ({ padding: p ? SPACE.xs : `${SPACE.xs} ${SPACE.sm}`, fontSize: p ? TYPE.h3 : TYPE.h2, c: K.ink });");
  assert.equal(out[3], "export const C = () => <YAxis tick={{ fontSize: 10 }} />;");
  assert.equal(run(out.join("\n"), { offScale: true }), out.join("\n"), "idempotent");
});

test("--svg rewrites SVG presentation attributes: a chart tick and a <text> fontSize", () => {
  const src = [
    'import { K } from "../../_kit";',
    "export const C = () => <g><YAxis tick={{ fontSize: 10, fill: K.ink }} /><text fontSize={11}>a</text><text fontSize=\"12\">b</text></g>;",
    "",
  ].join("\n");
  assert.equal(run(src, { offScale: true, svg: true }).split("\n")[1],
    "export const C = () => <g><YAxis tick={{ fontSize: TYPE.caption, fill: K.ink }} /><text fontSize={TYPE.caption}>a</text><text fontSize={TYPE.caption}>b</text></g>;");
  assert.equal(run(src, { offScale: true }), src, "without --svg the attributes stay");
});

// ── the CIS admin shell stays on the scale ────────────────────────────────────────────────────────────────────────

/** Raw literals left in the CIS shell (app/_kit/*.ts(x) outside core: Sidebar, Topbar, BottomNav, CommandPalette ...),
 *  which the page lint does not cover. Font sizes left are off-scale (15 / 17 px ...); spacing is off-scale (6 / 10 /
 *  14 px ...). Lower these when a change removes some; they may never grow. */
const SHELL_RAW_FONT_MAX = 5;
const SHELL_RAW_SPACING_MAX = 46;

test("CIS shell raw font sizes and spacing only shrink", () => {
  const linter = new Linter({ configType: "flat" });
  const config = [{
    files: ["**/*.{ts,tsx}"],
    languageOptions: { parser: tsParser, parserOptions: { ecmaFeatures: { jsx: true } } },
    plugins: { "aa-kit": plugin },
    rules: { "aa-kit/no-raw-font-size": "error", "aa-kit/no-raw-spacing": "error" },
  }];
  const n = { "aa-kit/no-raw-font-size": 0, "aa-kit/no-raw-spacing": 0 };
  for (const f of readdirSync(KIT).filter((name) => /\.tsx?$/.test(name))) {
    for (const m of linter.verify(readFileSync(join(KIT, f), "utf8"), config, { filename: join(KIT, f) })) {
      if (m.fatal) throw new Error(`${f}:${m.line} parse error: ${m.message}`);
      if (m.ruleId in n) n[m.ruleId] += 1;
    }
  }
  assert.ok(n["aa-kit/no-raw-font-size"] <= SHELL_RAW_FONT_MAX,
    `raw font sizes in the shell grew to ${n["aa-kit/no-raw-font-size"]} (max ${SHELL_RAW_FONT_MAX}): use TYPE`);
  assert.ok(n["aa-kit/no-raw-spacing"] <= SHELL_RAW_SPACING_MAX,
    `raw spacing in the shell grew to ${n["aa-kit/no-raw-spacing"]} (max ${SHELL_RAW_SPACING_MAX}): use SPACE / space()`);
});
