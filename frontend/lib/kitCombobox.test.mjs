// frontend/lib/kitCombobox.test.mjs
// AA-1243 — the rules of the kit Combobox (app/_kit/core/combobox.ts) and the server HTML of Combobox, TourPicker and TourListPicker
// (rendered like kitNumberFields.test.mjs: transpiled into a temporary folder inside frontend/). Typing, keys, a late
// answer and Escape in a browser: tests/e2e/visual/kit-combobox.spec.ts. Run: npm run test:unit.

import assert from "node:assert/strict";
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { comboStatus, keyAction, moveActive, opensAbove, searchTerm } from "../app/_kit/core/combobox.ts";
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
    ...(await load("Combobox")), ...(await load("TourPicker")), ...(await load("TourListPicker")),
    ...(await load("FormControls")), ...(await load("useI18n")),
    messages: (await load("combobox.messages")).COMBOBOX_MESSAGES,
  };
  h = require("react").createElement;
  ({ renderToStaticMarkup: render } = require("react-dom/server"));
});

after(() => {
  if (dir) rmSync(dir, { recursive: true, force: true });
});

const noop = () => {};
const never = () => new Promise(noop);
const TOUR = {
  id: "t-1", title: "Lantern Valley Walk", country: "Velmora", length: "4 days", note: "Lotus Boats",
  fromPrice: { amount: "1240.00", currency: "USD" }, badge: { tone: "success", label: "Agency price" },
};
const input = (html) => /<input[^>]*>/.exec(html)?.[0] ?? "";
const attr = (el, name) => new RegExp(` ${name}="([^"]*)"`).exec(el)?.[1];
/** The list row of a tour, as TourPicker hands it to the Combobox. */
const row = (tour) => render(kit.TourPicker({ value: null, onChange: noop, search: never }).props.renderOption(tour));

test("keyAction: arrows open or move, Enter picks, Escape closes only an open list", () => {
  const ready = { phase: "ready", count: 3, active: 0 };
  const none = { phase: "ready", count: 0, active: -1 };
  for (const key of ["ArrowDown", "ArrowUp"]) {
    assert.equal(keyAction(key, false, none), "open");
    assert.equal(keyAction(key, true, ready), "move");
  }
  assert.equal(keyAction("Enter", true, ready), "choose");
  assert.equal(keyAction("Enter", false, ready), null, "a closed list leaves Enter to the form");
  assert.equal(keyAction("Enter", true, none), "hold", "an open list never sends the form");
  assert.equal(keyAction("Enter", true, { phase: "busy", count: 0, active: -1 }), "hold");
  assert.equal(keyAction("Enter", true, { phase: "failed", count: 0, active: -1 }), "retry");
  assert.equal(keyAction("Enter", true, { phase: "ready", count: 2, active: 2 }), "hold");
  assert.equal(keyAction("Escape", true, none), "close");
  assert.equal(keyAction("Escape", false, ready), null, "a closed list leaves Escape to the drawer");
  for (const key of ["a", "Tab", "Home", "Backspace"]) assert.equal(keyAction(key, true, ready), null, key);
});

test("moveActive wraps at both ends", () => {
  assert.equal(moveActive(-1, "ArrowDown", 3), 0);
  assert.equal(moveActive(0, "ArrowDown", 3), 1);
  assert.equal(moveActive(2, "ArrowDown", 3), 0);
  assert.equal(moveActive(-1, "ArrowUp", 3), 2);
  assert.equal(moveActive(0, "ArrowUp", 3), 2);
  assert.equal(moveActive(2, "ArrowUp", 3), 1);
  assert.equal(moveActive(0, "ArrowDown", 0), -1);
});

test("the list opens under the box unless it does not fit there and there is more room above", () => {
  assert.equal(opensAbove(600, 400, 320), false);
  assert.equal(opensAbove(600, 100, 320), true);
  assert.equal(opensAbove(80, 100, 320), false);
});

test("searchTerm trims and keeps the limit of the route; comboStatus says what the list holds", () => {
  assert.equal(searchTerm("  lantern  "), "lantern");
  assert.equal(searchTerm("lantern valley", 8), "lantern", "cut, then trimmed");
  assert.equal(searchTerm("x".repeat(90), 80).length, 80);
  assert.equal(comboStatus("idle", 0), null);
  assert.equal(comboStatus("short", 0), "short");
  assert.equal(comboStatus("busy", 0), "searching");
  assert.equal(comboStatus("ready", 0), "none");
  assert.equal(comboStatus("ready", 2), "results");
  assert.equal(comboStatus("failed", 0), "failed");
});

test("the box is a combobox named by its Field, closed at first, with its test ids", () => {
  const testIds = { box: "b", list: "l", status: "s", option: "o" };
  const html = render(h(kit.Field, { label: "Tour", error: "Choose a tour." },
    h(kit.TourPicker, { value: null, onChange: noop, search: never, maxLength: 80, placeholder: "Name of the tour", testIds })));
  const box = input(html);
  for (const [name, value] of Object.entries({
    role: "combobox", "aria-expanded": "false", "aria-autocomplete": "list", autoComplete: "off", maxLength: "80",
    placeholder: "Name of the tour", "data-testid": "b", "aria-invalid": "true", value: "",
  })) assert.equal(attr(box, name), value, name);
  assert.match(html, new RegExp(`<span id="${attr(box, "aria-labelledby")}"[^>]*>Tour<`));
  assert.match(html, new RegExp(`<span id="${attr(box, "aria-describedby")}"[^>]*>Choose a tour.<`));
  assert.equal(attr(box, "aria-controls"), undefined, "no list to point at");
  assert.match(html, /<span role="status" data-testid="s"/);
  assert.doesNotMatch(html, /listbox/);
});

test("a picked option shows its name, an aria-label names the box, disabled reaches it", () => {
  const box = input(render(h(kit.TourPicker, { value: TOUR, onChange: noop, search: never, disabled: true, "aria-label": "Tour" })));
  assert.equal(attr(box, "value"), "Lantern Valley Walk");
  assert.equal(attr(box, "aria-label"), "Tour");
  assert.equal(attr(box, "aria-labelledby"), undefined);
  assert.match(box, / disabled=""/);
});

test("a tour's row shows the fields the app gives and nothing for the others", () => {
  const full = row(TOUR);
  for (const text of ["Lantern Valley Walk", "Velmora · 4 days · Lotus Boats", "from", "1,240.00 USD", "Agency price"]) {
    assert.ok(full.includes(text), text);
  }
  const bare = row({ id: "t-2", title: "Highland Tea", country: null, length: "", fromPrice: null, badge: null });
  assert.equal(bare.split(/<[^>]*>/).join(""), "Highland Tea");
  assert.equal(row({ id: "t-3", title: "Island Lanes", length: "3 days" }).split(/<[^>]*>/).join(""), "Island Lanes3 days");
});

test("describe adds the facts that arrive after the search, and never reaches the box", () => {
  let label = null;
  const describe = (tour) => ({ ...tour, badge: label ? { tone: "warning", label } : null });
  const draw = () => kit.TourPicker({ value: null, onChange: noop, search: never, describe }).props;
  assert.doesNotMatch(render(draw().renderOption(TOUR)), /Simulated price/);
  label = "Simulated price";
  assert.match(render(draw().renderOption(TOUR)), /Simulated price/);
  assert.equal("describe" in draw(), false);
});

test("a list of tours: an empty box, the count, and one chip per tour that takes it off", () => {
  const chips = (props) => render(h(kit.Field, { label: "Tours" },
    h(kit.TourListPicker, { onAdd: noop, onRemove: noop, search: never, testIds: { box: "b", chips: "c" }, ...props })));
  const none = chips({ tours: [] });
  assert.equal(attr(input(none), "value"), "");
  assert.doesNotMatch(none, /<button|role="group"/);
  const html = chips({ tours: [TOUR, { id: "t-9", title: "t-9" }] });
  assert.match(html, new RegExp(`<span id="${attr(input(html), "aria-labelledby")}"[^>]*>Tours<`));
  assert.match(html, /role="group" aria-label="2 tours chosen" data-testid="c"/);
  const buttons = html.match(/<button.*?<\/button>/g);
  assert.deepEqual(buttons.map((b) => b.split(/<[^>]*>/).join("")), ["Lantern Valley Walk", "t-9"]);
  for (const b of buttons) assert.match(b, /title="Take off the list".*aria-pressed="true"/);
  assert.equal(chips({ tours: [TOUR], disabled: true }).match(/ disabled=""/g).length, 2, "the box and the chip");
});

test("a pick of a tour already on the list changes nothing", () => {
  const added = [];
  let pick;
  function Probe() {
    const el = kit.TourListPicker({ tours: [TOUR], onAdd: (x) => added.push(x.id), onRemove: noop, search: never });
    pick = el.props.children[0].props.onChange;
    return null;
  }
  render(h(Probe));
  pick(TOUR);
  pick(null);
  pick({ id: "t-2", title: "Highland Tea" });
  assert.deepEqual(added, ["t-2"]);
});

test("the words come in Vietnamese too", () => {
  const { en, vi } = kit.messages;
  assert.deepEqual(Object.keys(vi).sort(), Object.keys(en).sort());
  assert.equal(en.results(1), "1 result");
  assert.equal(en.results(3), "3 results");
  assert.equal(vi.short(2), "Gõ ít nhất 2 chữ cái.");
  const store = { getSnapshot: () => "vi", subscribe: () => noop };
  const el = kit.TourPicker({ value: null, onChange: noop, search: never }).props.renderOption(TOUR);
  assert.match(render(h(kit.I18nProvider, { store, initialLang: "vi" }, el)), />từ </);
});
