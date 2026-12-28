// frontend/lib/kitNumberFields.test.mjs
// AA-1243 (S300 UI audit P2-10) — the kit number and day-of-year rules (app/_kit/core/numberFields.ts) and the server
// HTML of NumberStepper, PercentField, MonthDayField and SearchField (rendered like kitCountrySelect.test.mjs:
// transpiled into a temporary folder inside frontend/). Typing, stepping and Escape in a browser:
// tests/e2e/visual/kit-number-fields.spec.ts. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import {
  daysInMonth, monthDayText, parseMonthDay, parseNumberText, stepValue,
} from "../app/_kit/core/numberFields.ts";
import { scratchDir } from "./testScratch.mjs";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const CORE = join(FRONTEND, "app", "_kit", "core");
const require = createRequire(join(FRONTEND, "package.json"));
const ts = require("typescript");

let dir;
let kit;
let h;
let render;

before(async () => {
  dir = scratchDir(FRONTEND, ".kit-render-");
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
  const load = (name) => import(pathToFileURL(join(dir, `${name}.mjs`)).href);
  kit = {
    ...(await load("NumberFields")), ...(await load("MonthDayField")), ...(await load("SearchField")),
    ...(await load("FormControls")), ...(await load("useI18n")),
  };
  h = require("react").createElement;
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const noop = () => {};
/** The opening tag of the first `name` element. */
const tag = (html, name) => new RegExp(`<${name}[^>]*>`).exec(html)?.[0] ?? "";
const attr = (el, name) => new RegExp(` ${name}="([^"]*)"`).exec(el)?.[1];
/** The text of the element with this id. */
const byId = (html, id) => new RegExp(` id="${id}"[^>]*>([^<]*)<`).exec(html)?.[1];

test("parseNumberText: empty, the text as typed, or why it is not accepted", () => {
  const free = { decimals: 2 };
  assert.equal(parseNumberText("", free), null);
  assert.equal(parseNumberText("  ", free), null);
  assert.equal(parseNumberText(null, free), null);
  assert.deepEqual(parseNumberText(" 12.50 ", free), { value: "12.50" });
  assert.deepEqual(parseNumberText("-3", free), { value: "-3" });
  for (const text of ["abc", "12,5", "1,000", "1e3", "12.", ".5", "+1", "--1", "0x10", "1 0", "NaN"]) {
    assert.deepEqual(parseNumberText(text, free), { error: "notNumber" }, text);
  }
  assert.deepEqual(parseNumberText("1.234", free), { error: "tooManyDecimals" });
  assert.deepEqual(parseNumberText("1.5"), { error: "tooManyDecimals" }); // whole numbers by default
});

test("parseNumberText: the range is inclusive, exact, and takes numbers or decimal strings", () => {
  const range = { min: 0, max: "99.99", decimals: 3 };
  assert.deepEqual(parseNumberText("0", range), { value: "0" });
  assert.deepEqual(parseNumberText("99.990", range), { value: "99.990" });
  assert.deepEqual(parseNumberText("99.991", range), { error: "aboveMax" });
  assert.deepEqual(parseNumberText("-0.001", range), { error: "belowMin" });
  assert.deepEqual(parseNumberText("-5", { min: null, max: undefined }), { value: "-5" });
  // beyond what a float can tell apart
  assert.deepEqual(parseNumberText("9007199254740993", { max: "9007199254740992" }), { error: "aboveMax" });
  // a small number prints as 1e-7
  assert.deepEqual(parseNumberText("0.0000001", { min: 0.0000001, decimals: 7 }), { value: "0.0000001" });
  assert.deepEqual(parseNumberText("0.00000009", { min: 0.0000001, decimals: 8 }), { error: "belowMin" });
});

test("stepValue: exact decimals, no float noise, no trailing zeros", () => {
  assert.equal(stepValue("0.1", 0.2), "0.3");
  assert.equal(stepValue("0.3", -0.1), "0.2");
  assert.equal(stepValue("12.50", "0.5"), "13");
  assert.equal(stepValue("12.50", 0.25), "12.75");
  assert.equal(stepValue("0", -1), "-1");
  assert.equal(stepValue("-0.5", 0.25), "-0.25");
  assert.equal(stepValue("9007199254740992", 1), "9007199254740993");
});

test("stepValue: stays inside the range and never goes against the direction", () => {
  assert.equal(stepValue("89", 5, 0, 90), "90");
  assert.equal(stepValue("90", 1, 0, 90), "90");
  assert.equal(stepValue("90.0", 1, 0, 90), "90.0");
  assert.equal(stepValue("0", -1, 0, 90), "0");
  assert.equal(stepValue("120", 1, 0, 90), "120"); // up from above the maximum: unchanged
  assert.equal(stepValue("120", -1, 0, 90), "90"); // down from above it: the nearest limit
  assert.equal(stepValue("-4", 1, 0, 90), "0");
  assert.equal(stepValue("", 1, 0, 90), "0");
  assert.equal(stepValue("", 1, 5, 90), "5");
  assert.equal(stepValue("", -1, null, -2), "-2");
  assert.equal(stepValue("abc", 1, 0, 90), "abc");
  assert.equal(stepValue("5", 0, 0, 90), "5");
  assert.equal(stepValue("5", "x", 0, 90), "5");
});

test("the day of a year: 29 February is a day, 30 February and 31 April are not", () => {
  assert.deepEqual(parseMonthDay("02-29"), { month: 2, day: 29 });
  assert.deepEqual(parseMonthDay("12-31"), { month: 12, day: 31 });
  for (const text of ["02-30", "04-31", "00-10", "13-01", "01-00", "1-1", "2026-01-01", "", null]) {
    assert.equal(parseMonthDay(text), null, String(text));
  }
  assert.equal(monthDayText(2, 29), "02-29");
  assert.equal(monthDayText(11, 5), "11-05");
  assert.deepEqual([1, 2, 4, 12].map(daysInMonth), [31, 29, 30, 31]);
  assert.equal(daysInMonth(0), 31); // no month chosen yet
});

test("NumberStepper in a Field: named by the label alone, hint and unit read with it, limits exposed", () => {
  const html = render(h(kit.Field, { label: "Free days", hint: "Before the start.", required: true },
    h(kit.NumberStepper, { value: "14", onChange: noop, min: 0, max: 90, unit: "days", name: "free_days", "data-x": "1" })));
  const input = tag(html, "input");
  assert.equal(byId(html, attr(input, "aria-labelledby")), "Free days");
  assert.deepEqual(attr(input, "aria-describedby").split(" ").map((id) => byId(html, id)), ["Before the start.", "days"]);
  assert.equal(attr(input, "aria-required"), "true");
  assert.equal(attr(input, "aria-invalid"), undefined);
  assert.equal(attr(input, "inputMode") ?? attr(input, "inputmode"), "numeric");
  for (const [name, value] of Object.entries({
    type: "text", role: "spinbutton", value: "14", name: "free_days", "data-x": "1",
    "aria-valuenow": "14", "aria-valuemin": "0", "aria-valuemax": "90",
  })) assert.equal(attr(input, name), value, name);
  // The box is the label's first control: a click on the label must not press a button.
  assert.ok(html.indexOf("<input") < html.indexOf("<button"));
  const [minus, plus] = html.match(/<button[^>]*>/g);
  assert.equal(attr(minus, "aria-label"), "Decrease");
  assert.equal(attr(plus, "aria-label"), "Increase");
  assert.equal(attr(plus, "aria-labelledby"), `${attr(plus, "id")} ${attr(input, "aria-labelledby")}`);
});

test("NumberStepper: an out-of-range value is shown as it is, marked invalid, and says why", () => {
  const html = render(h(kit.NumberStepper, { value: "120", onChange: noop, min: 0, max: 90, "aria-label": "Free days" }));
  const input = tag(html, "input");
  assert.equal(attr(input, "value"), "120");
  assert.equal(attr(input, "aria-invalid"), "true");
  assert.equal(byId(html, attr(input, "aria-describedby")), "The highest value is 90.");
  assert.equal(attr(input, "aria-label"), "Free days");
  assert.equal(attr(input, "aria-labelledby"), undefined);
  const [minus, plus] = html.match(/<button[^>]*>/g);
  assert.equal(attr(minus, "aria-label"), "Decrease: Free days");
  assert.doesNotMatch(minus, / disabled/);
  assert.match(plus, / disabled/);
  // The Field's own error keeps its mark on a readable value.
  const field = render(h(kit.Field, { label: "Free days", error: "Ask first." }, h(kit.NumberStepper, { value: "5", onChange: noop })));
  assert.equal(attr(tag(field, "input"), "aria-invalid"), "true");
  const off = render(h(kit.NumberStepper, { value: "5", onChange: noop, disabled: true }));
  assert.equal(off.match(/<(input|button)[^>]* disabled/g).length, 3);
});

test("PercentField: the percentage as typed with two decimals, never a fraction", () => {
  const html = render(h(kit.PercentField, { value: "12.50", onChange: noop, max: 100, "aria-label": "Deposit" }));
  const input = tag(html, "input");
  assert.equal(attr(input, "value"), "12.50");
  assert.equal(attr(input, "aria-valuenow"), "12.5");
  assert.equal(attr(input, "aria-invalid"), undefined);
  assert.equal(attr(input, "inputMode") ?? attr(input, "inputmode"), "decimal");
  assert.equal(byId(html, attr(input, "aria-describedby")), "%");
  assert.equal(attr(tag(render(h(kit.PercentField, { value: "12.345", onChange: noop })), "input"), "aria-invalid"), "true");
});

test("MonthDayField: a named group, the month's own days, month numbers before hydration", () => {
  const html = render(h(kit.Field, { label: "Season starts", hint: "Every year." },
    h(kit.MonthDayField, { value: "02-29", onChange: noop, name: "season", "data-x": "1" })));
  const group = /<span[^>]*role="group"[^>]*>/.exec(html)[0];
  assert.equal(byId(html, attr(group, "aria-labelledby")), "Season starts");
  assert.equal(attr(group, "data-x"), "1");
  const [month, day] = html.match(/<select.*?<\/select>/g);
  assert.equal(attr(month, "aria-label"), "Month");
  assert.equal(attr(day, "aria-label"), "Day");
  assert.equal(byId(html, attr(tag(day, "select"), "aria-describedby")), "Every year.");
  assert.match(month, /<option value="2" selected="">02<\/option>/);
  assert.match(day, /<option value="29" selected="">29<\/option><\/select>/); // 29 is the last one
  assert.doesNotMatch(html, /February/);
  assert.doesNotMatch(html, / aria-invalid=/);
  assert.match(html, /<input type="hidden" name="season" value="02-29"\/>/);
});

test("MonthDayField: a stored value that is no day stays visible and is marked invalid", () => {
  const html = render(h(kit.MonthDayField, { value: "04-31", onChange: noop }));
  assert.match(html, /<option value="04-31" disabled="" selected="">04-31 \(not a day\)<\/option>/);
  assert.equal(html.match(/<select[^>]*aria-invalid="true"/g).length, 2);
  const empty = render(h(kit.MonthDayField, { value: "", onChange: noop, disabled: true }));
  assert.match(empty, /<option value="" selected="">Month<\/option>/);
  assert.doesNotMatch(empty, / aria-invalid=|type="hidden"/);
  assert.equal(empty.match(/<select[^>]* disabled/g).length, 2);
});

test("SearchField: a search input, the clear button only when there is text to clear", () => {
  const html = render(h(kit.SearchField, { value: "lantern", onChange: noop, "aria-label": "Find a boat", placeholder: "Name" }));
  const input = tag(html, "input");
  assert.equal(attr(input, "type"), "search");
  assert.equal(attr(input, "aria-label"), "Find a boat");
  assert.equal(attr(input, "placeholder"), "Name");
  assert.match(html, /<button[^>]*aria-label="Clear search"/);
  assert.match(html, /<svg[^>]*aria-hidden="true"/);
  for (const props of [{ value: "" }, { value: "x", disabled: true }, { value: "x", readOnly: true }]) {
    assert.doesNotMatch(render(h(kit.SearchField, { onChange: noop, ...props })), /<button/);
  }
  const field = render(h(kit.Field, { label: "Boat", error: "Too short." }, h(kit.SearchField, { value: "x", onChange: noop })));
  assert.equal(attr(tag(field, "input"), "aria-invalid"), "true");
  assert.equal(byId(field, attr(tag(field, "input"), "aria-describedby")), "Too short.");
});

test("the fields speak Vietnamese", () => {
  const store = { get: () => "vi", set: noop, subscribe: () => noop };
  const vi = (el) => render(h(kit.I18nProvider, { store, initialLang: "vi" }, el));
  const number = vi(h(kit.NumberStepper, { value: "x", onChange: noop }));
  assert.match(number, /aria-label="Giảm"/);
  assert.match(number, /aria-label="Tăng"/);
  assert.match(number, /Không phải số/);
  const day = vi(h(kit.MonthDayField, { value: "02-30", onChange: noop }));
  assert.match(day, /aria-label="Tháng"/);
  assert.match(day, /02-30 \(không phải một ngày\)/);
  assert.match(vi(h(kit.SearchField, { value: "x", onChange: noop })), /aria-label="Xoá tìm kiếm"/);
});
