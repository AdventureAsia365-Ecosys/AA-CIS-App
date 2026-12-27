// frontend/lib/kitChart.test.mjs
// AA-1232 (S300 UI audit P1-09) — the kit chart tokens (app/_kit/core/chart.ts) and the kit Sparkline
// (core/Sparkline.tsx). Run: npm run test:unit. Same harness as kitA11y.test.mjs (the core transpiled into a temporary
// folder inside frontend/, rendered with react-dom/server). The colour checks of the slots themselves (3:1, colour-vision
// deficiency, the audit's order) are in tokensContrast.test.mjs. Checks:
//   1. CHART_SERIES names the eight --aa-chart-* tokens in slot order, each defined in both theme blocks; seriesColor
//      wraps; the chrome and the tooltip read the chart roles (no hue name, never a raw hex);
//   2. Sparkline: the drawing is aria-hidden and focusable="false", a visually hidden sentence says the trend (kit words
//      EN / VI, or the caller's summary), fewer than two numbers draw an empty box of the same size and no words, a gap
//      keeps its x position, a domain clamps, the limit marks take the status roles (warning dashed, danger solid);
//   3. every Recharts chart drawn inside an aria-hidden wrapper sets accessibilityLayer={false} (else its surface is a
//      hidden tab stop, the B8-6 defect), and the Overview and Delivery sparklines are the kit Sparkline.

import assert from "node:assert/strict";
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createRequire } from "node:module";
import { scratchDir } from "./testScratch.mjs";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const CORE = join(FRONTEND, "app", "_kit", "core");
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");

let dir;
let C; // chart.ts
let S; // Sparkline.tsx
let I; // useI18n.ts
let React;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-chart-");
  for (const name of readdirSync(CORE).filter((n) => /\.(ts|tsx)$/.test(n))) {
    const src = readFileSync(join(CORE, name), "utf8");
    const out = ts.transpileModule(src, {
      compilerOptions: {
        module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX,
        verbatimModuleSyntax: false, isolatedModules: true,
      },
      fileName: name,
    }).outputText.replace(/(from\s+|import\s*\(\s*|import\s+)(["'])(\.\/[^"']+)\2/g, "$1$2$3.mjs$2");
    writeFileSync(join(dir, name.replace(/\.(ts|tsx)$/, ".mjs")), out);
  }
  const load = (n) => import(pathToFileURL(join(dir, n)).href);
  C = await load("chart.mjs");
  S = await load("Sparkline.mjs");
  I = await load("useI18n.mjs");
  React = require("react");
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const h = (...a) => React.createElement(...a);
const TOKENS = readFileSync(join(CORE, "tokens.css"), "utf8");

// ── 1. chart tokens ──────────────────────────────────────────────────────────────────────────────────────────────

test("CHART_SERIES is the eight chart slots in order, each defined in both theme blocks", () => {
  assert.deepEqual([...C.CHART_SERIES], [1, 2, 3, 4, 5, 6, 7, 8].map((i) => `var(--aa-chart-${i})`));
  const light = TOKENS.slice(0, TOKENS.indexOf('[data-theme="dark"] {'));
  const dark = TOKENS.slice(TOKENS.indexOf('[data-theme="dark"] {'), TOKENS.indexOf("/* ── Role tier"));
  for (let i = 1; i <= 8; i++) {
    assert.match(light, new RegExp(`--aa-chart-${i}:\\s+#[0-9A-F]{6};`), `light slot ${i}`);
    assert.match(dark, new RegExp(`--aa-chart-${i}:\\s+#[0-9A-F]{6};`), `dark slot ${i}`);
  }
  assert.equal(C.CHART_PAIRS_MAX, 3);
});

test("seriesColor takes the slots in order and wraps after the eighth", () => {
  assert.equal(C.seriesColor(0), "var(--aa-chart-1)");
  assert.equal(C.seriesColor(7), "var(--aa-chart-8)");
  assert.equal(C.seriesColor(8), "var(--aa-chart-1)");
  assert.equal(C.seriesColor(-1), "var(--aa-chart-8)");
});

test("the chart chrome and the tooltip read the chart roles", () => {
  assert.deepEqual(C.CHART, {
    grid: "var(--aa-chart-grid)", axis: "var(--aa-chart-axis)", label: "var(--aa-chart-label)",
    tooltipBg: "var(--aa-chart-tooltip-bg)", tooltipFg: "var(--aa-chart-tooltip-fg)",
  });
  assert.equal(C.CHART_TOOLTIP.contentStyle.background, C.CHART.tooltipBg);
  assert.equal(C.CHART_TOOLTIP.contentStyle.color, C.CHART.tooltipFg);
  assert.equal(C.CHART_TOOLTIP.labelStyle.color, C.CHART.tooltipFg);
  assert.equal(C.CHART_TOOLTIP.itemStyle.color, C.CHART.tooltipFg, "tooltip text never takes the series colour");
  for (const role of ["grid", "axis", "label", "tooltip-bg", "tooltip-fg"]) {
    assert.match(TOKENS, new RegExp(`--aa-chart-${role}:\\s+var\\(--aa-[a-z0-9-]+\\);`), role);
  }
});

// ── 2. Sparkline ─────────────────────────────────────────────────────────────────────────────────────────────────

const spark = (props) => render(h(S.Sparkline, props));

test("the drawing is hidden from assistive technology and never a tab stop; a hidden sentence says the trend", () => {
  const html = spark({ values: [3.1, 2.9, 3.4, 4.2] });
  assert.match(html, /^<span data-kit-sparkline="" style="[^"]*position:relative/);
  assert.match(html, /<svg aria-hidden="true" focusable="false"/);
  assert.doesNotMatch(html, /tabindex|role="img"|role="application"/i);
  assert.match(html, /<span style="[^"]*clip:rect\(0, 0, 0, 0\)[^"]*">Trend over 4 points, from 3.1 to 4.2<\/span>/);
  assert.match(html, /stroke:var\(--aa-chart-1\)/, "the first chart slot by default");
});

test("the caller's summary and number format win; the default words are translated", () => {
  assert.match(spark({ values: [1, 2], summary: "Rising, last 2 a week" }), />Rising, last 2 a week<\/span>/);
  assert.match(spark({ values: [1000, 2500], format: (n) => `${n / 1000}k` }), />Trend over 2 points, from 1k to 2.5k</);
  const store = { subscribe: () => () => {}, getSnapshot: () => "vi", setLang: () => {} };
  const vi = render(h(I.I18nProvider, { store, initialLang: "vi" }, h(S.Sparkline, { values: [1, 2] })));
  assert.match(vi, />Xu hướng qua 2 điểm, từ 1 đến 2<\/span>/);
});

test("fewer than two numbers: an empty box of the same size, no drawing and no words", () => {
  for (const values of [[], [5], [null, 7, NaN]]) {
    const html = spark({ values, width: 72, height: 22 });
    assert.match(html, /^<span data-kit-sparkline="" data-empty="true" style="[^"]*width:72px;height:22px/, html);
    assert.doesNotMatch(html, /<svg|Trend/);
  }
});

test("points: x by index over the whole series (a gap keeps its place), y in the range or the given domain", () => {
  assert.deepEqual(S.sparkPoints([0, 10], 24), [[0, 22], [100, 2]]);
  assert.deepEqual(S.sparkPoints([0, null, 10], 24), [[0, 22], [100, 2]]);
  assert.deepEqual(S.sparkPoints([0, 5, null, 10], 24).map(([x]) => x), [0, 33.33, 100]);
  assert.deepEqual(S.sparkPoints([5, 5], 24).map(([, y]) => y), [12, 12], "a flat line sits in the middle");
  assert.deepEqual(S.sparkPoints([50, 100], 44, { min: 0, max: 100 }).map(([, y]) => y), [22, 2]);
  assert.deepEqual(S.sparkPoints([150, 0], 44, { min: 0, max: 100 }).map(([, y]) => y), [2, 42], "clamped to the box");
  assert.deepEqual(S.sparkRange([2, 4], {}, [9]), [2, 9], "a limit above the values widens the range");
  const html = spark({ values: [10, null, 30], summary: "x" });
  assert.match(html, /points="0,22 100,2"/);
});

test("limit marks take the status roles: warning dashed, danger solid", () => {
  const html = spark({ values: [38, 66], height: 44, min: 0, max: 100,
    marks: [{ value: 70, tone: "warning" }, { value: 85, tone: "danger" }] });
  const warn = html.match(/<line data-kit-spark-mark="warning"[^>]*>/)?.[0] ?? "";
  const crit = html.match(/<line data-kit-spark-mark="danger"[^>]*>/)?.[0] ?? "";
  assert.match(warn, /stroke:var\(--aa-warning-solid\)/);
  assert.match(warn, /stroke-dasharray:4 3/);
  assert.match(crit, /stroke:var\(--aa-danger-solid\)/);
  assert.doesNotMatch(crit, /dasharray/);
  assert.match(warn, /y1="14"/, "70 of 0..100 in a 44 px box (2 px pad)");
});

test("area fills under the line with a tint of its colour", () => {
  const html = spark({ values: [1, 3, 2], area: true, color: "var(--aa-chart-2)" });
  assert.match(html, /<polygon points="0,24 0,22 50,2 100,12 100,24" style="fill:color-mix\(in srgb, var\(--aa-chart-2\) 14%, transparent\)/);
});

// ── 3. call sites ────────────────────────────────────────────────────────────────────────────────────────────────

test("a Recharts chart inside an aria-hidden wrapper has no keyboard layer; Overview and Delivery use the kit", () => {
  const walk = (d) => readdirSync(d, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? (e.name === "node_modules" || e.name.startsWith(".") ? [] : walk(join(d, e.name)))
      : /\.tsx$/.test(e.name) ? [join(d, e.name)] : []);
  const offenders = [];
  for (const f of walk(join(FRONTEND, "app"))) {
    const src = readFileSync(f, "utf8");
    // A wrapper that ends its opening tag with aria-hidden, then a ResponsiveContainer: every chart inside it until the
    // container closes must set accessibilityLayer={false} (Recharts otherwise makes the surface a tab stop).
    for (const m of src.matchAll(/aria-hidden(?:="true")?>\s*<ResponsiveContainer[\s\S]*?<\/ResponsiveContainer>/g)) {
      for (const [tag] of m[0].matchAll(/<(?:Line|Bar|Area|Composed|Pie|Scatter)Chart\b[^>]*>/g)) {
        if (!/accessibilityLayer=\{false\}/.test(tag)) offenders.push(`${f.slice(FRONTEND.length)}: ${tag.slice(0, 60)}`);
      }
    }
  }
  assert.deepEqual(offenders, []);
  const panels = readFileSync(join(FRONTEND, "app", "admin", "overview", "_status", "Panels.tsx"), "utf8");
  assert.match(panels, /<Sparkline values=\{tile\.series\}/);
  assert.doesNotMatch(panels, /from "recharts"/);
  const delivery = readFileSync(join(FRONTEND, "app", "admin", "platform", "delivery", "DeliveryPage.tsx"), "utf8");
  assert.match(delivery, /<Sparkline values=\{sparkSeries\(app, metric\)/);
});
