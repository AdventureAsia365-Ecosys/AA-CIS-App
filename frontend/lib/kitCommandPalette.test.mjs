// frontend/lib/kitCommandPalette.test.mjs — AA-1293: the rules of the kit CommandPalette (core/commandPalette.ts): what
// matches, the order, an answer to older words, a stopped, failed or refused search, and what the palette says; and its
// markup. The keys, the focus and axe in a browser: tests/e2e/visual/kit-palette.spec.ts. Run: npm run test:unit
import assert from "node:assert/strict";
import { readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import {
  activeIndex, askSource, flattenGroups, matchesTerm, NO_ANSWERS, paletteGroups, paletteNotes, paletteStatus, searches,
  withAnswer,
} from "../app/_kit/core/commandPalette.ts";
import { scratchDir } from "./testScratch.mjs";

const never = async () => ({ rows: [] });
const TOURS = { id: "tours", title: "Tours", search: never };
const PEOPLE = { id: "people", title: "People", search: never };
const row = (key, over = {}) => ({ key, label: key, href: `/${key}`, ...over });
const WORDS = { actions: "Actions", pages: "Pages" };
const base = { term: "", actions: [], pages: [], sources: [TOURS, PEOPLE], answers: NO_ANSWERS, words: WORDS };
const shape = (over) => paletteGroups({ ...base, ...over }).map((g) => [g.title, g.items.map((i) => i.row.key)]);

test("every word typed is in the label or the keywords, without case and accents", () => {
  assert.equal(matchesTerm({ label: "Đà Lạt trips" }, "da lat"), true);
  assert.equal(matchesTerm({ label: "New trip" }, "trip new"), true);
  assert.equal(matchesTerm({ label: "Jobs", keywords: ["Công việc"] }, "cong viec"), true);
  assert.equal(matchesTerm({ label: "New trip" }, "new tour"), false);
  assert.equal(matchesTerm({ label: "Anything" }, ""), true);
});

test("an empty box lists the actions, then the pages; the words narrow both", () => {
  const actions = [{ id: "new", label: "New trip" }, { id: "help", label: "Keyboard shortcuts" }];
  const pages = [row("trips", { label: "Trips" }), row("jobs", { label: "Jobs" })];
  assert.deepEqual(shape({ actions, pages }), [["Actions", ["new", "help"]], ["Pages", ["trips", "jobs"]]]);
  assert.deepEqual(shape({ actions, pages, term: "trip" }), [["Actions", ["new"]], ["Pages", ["trips"]]]);
  assert.deepEqual(shape({ actions, pages, term: "zzz" }), []);
});

test("an action registered twice stands once, the last one", () => {
  const [group] = paletteGroups({ ...base, actions: [{ id: "new", label: "New" }, { id: "new", label: "New trip" }] });
  assert.deepEqual(group.items.map((i) => i.action.label), ["New trip"]);
});

test("the sources follow in the app's order whichever answers first; a row may name its heading", () => {
  let answers = withAnswer(NO_ANSWERS, "lan", "people", { rows: [row("p1")] });
  answers = withAnswer(answers, "lan", "tours", { rows: [row("t1"), row("j1", { group: "Jobs" }), row("t2")] });
  const found = { term: "lan", answers, pages: [row("lanes")] };
  assert.deepEqual(shape(found), [["Pages", ["lanes"]], ["Tours", ["t1", "t2"]], ["Jobs", ["j1"]], ["People", ["p1"]]]);
  const keys = flattenGroups(paletteGroups({ ...base, ...found })).map((i) => i.key);
  assert.equal(new Set(keys).size, keys.length);
});

test("rows that answer other words are never listed, and an answer to new words drops the old ones", () => {
  const old = withAnswer(NO_ANSWERS, "lan", "tours", { rows: [row("t1")] });
  assert.deepEqual(shape({ term: "lant", answers: old }), []);
  assert.deepEqual(paletteNotes([TOURS], withAnswer(NO_ANSWERS, "lan", "tours", "failed"), "lant"), []);
  const next = withAnswer(old, "lant", "people", { rows: [] });
  assert.deepEqual(next, { term: "lant", by: { people: { rows: [] } } });
});

test("a stopped search answers nothing, a failed one says so, also when it fails at once", async () => {
  const stop = new AbortController();
  let release;
  const slow = { ...TOURS, search: () => new Promise((done) => { release = done; }) };
  const asked = askSource(slow, "lan", stop.signal);
  stop.abort();
  release({ rows: [row("t1")] });
  assert.equal(await asked, null);

  const live = new AbortController().signal;
  assert.equal(await askSource({ ...TOURS, search: async () => { throw new Error("502"); } }, "lan", live), "failed");
  assert.equal(await askSource({ ...TOURS, search: () => { throw new Error("now"); } }, "lan", live), "failed");
  assert.deepEqual(await askSource({ ...TOURS, search: async (q) => ({ refusal: q }) }, "a@b", live), { refusal: "a@b" });
});

test("one source that fails or refuses leaves the rows of the others", () => {
  let answers = withAnswer(NO_ANSWERS, "lan", "tours", "failed");
  answers = withAnswer(answers, "lan", "people", { rows: [row("p1")], notice: "Names only" });
  assert.deepEqual(shape({ term: "lan", answers }), [["People", ["p1"]]]);
  assert.deepEqual(paletteNotes([TOURS, PEOPLE], answers, "lan").map((n) => [n.kind, n.source, n.text]),
    [["failed", "Tours", undefined], ["notice", "People", "Names only"]]);
  assert.deepEqual(paletteNotes([TOURS], withAnswer(NO_ANSWERS, "lan", "tours", { refusal: "Whole address" }), "lan")
    .map((n) => [n.kind, n.text]), [["refusal", "Whole address"]]);
});

test("the mark stays on its row when rows arrive above it, and goes to the first when that row is gone", () => {
  const items = (...keys) => keys.map((key) => ({ key, row: row(key) }));
  assert.equal(activeIndex(items("a", "b"), null), 0);
  assert.equal(activeIndex(items("new", "a", "b"), "b"), 2);
  assert.equal(activeIndex(items("a"), "gone"), 0);
  assert.equal(activeIndex([], "a"), -1);
});

test("what the palette says: too short, searching until every source answered, nothing found, results", () => {
  const say = (over) => paletteStatus({ term: "lan", minChars: 2, sources: [TOURS, PEOPLE], answers: NO_ANSWERS, count: 0, ...over });
  assert.equal(searches("", 0), false, "an empty box never searches");
  assert.equal(say({ term: "" }), null);
  assert.equal(say({ term: "l", count: 3 }), "short");
  const one = withAnswer(NO_ANSWERS, "lan", "tours", { rows: [] });
  assert.equal(say({ answers: one, count: 1 }), "searching");
  const both = withAnswer(one, "lan", "people", { rows: [] });
  assert.equal(say({ answers: both }), "none");
  assert.equal(say({ answers: both, count: 2 }), "results");
  assert.equal(say({ answers: withAnswer(one, "lan", "people", "failed") }), null, "the failed line says it");
  assert.equal(say({ sources: [], term: "l" }), "none", "without a source nothing is too short");
});

// The markup: the core transpiled into a scratch folder, like kitShellFrame.test.mjs.
const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const CORE = join(FRONTEND, "app", "_kit", "core");
const require = createRequire(join(FRONTEND, "package.json"));
let dir;
let kit;

before(async () => {
  const ts = require("typescript");
  dir = scratchDir(FRONTEND, ".kit-palette-");
  for (const name of readdirSync(CORE).filter((n) => /\.(ts|tsx)$/.test(n))) {
    const out = ts.transpileModule(readFileSync(join(CORE, name), "utf8"), {
      compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, isolatedModules: true },
      fileName: name,
    }).outputText.replace(/(from\s+|import\s*\(\s*|import\s+)(["'])(\.\/[^"']+)\2/g, "$1$2$3.mjs$2");
    writeFileSync(join(dir, name.replace(/\.(ts|tsx)$/, ".mjs")), out);
  }
  const load = (name) => import(pathToFileURL(join(dir, name)).href);
  kit = { ...(await load("CommandPalette.mjs")), ...(await load("ShellFrame.mjs")), ...(await load("ShortcutHelp.mjs")),
    ...(await load("useShortcuts.mjs")) };
});
after(() => dir && rmSync(dir, { recursive: true, force: true }));

function draw(element, props) {
  const { createElement } = require("react");
  return require("react-dom/server").renderToStaticMarkup(createElement(element, props));
}
const PROPS = { open: true, onClose: () => {}, pages: [row("trips", { label: "Trips" })], sources: [TOURS], minChars: 2,
  debounceMs: 200, onNavigate: () => {}, words: { placeholder: "Search", label: "Global search" }, testIds: { row: (r) => `row-${r.key}` } };

test("markup: a named dialog with one combobox that points at its list and the marked option", () => {
  const html = draw(kit.CommandPalette, PROPS);
  assert.match(html, /role="dialog" aria-modal="true" aria-label="Global search"/);
  const input = html.match(/<input[^>]*>/)[0];
  assert.match(input, /role="combobox"/);
  assert.match(input, /aria-expanded="true"/);
  const list = input.match(/aria-controls="([^"]+)"/)[1];
  const active = input.match(/aria-activedescendant="([^"]+)"/)[1];
  assert.ok(html.includes(`id="${list}" role="listbox" aria-label="Global search"`));
  assert.ok(html.includes(`id="${active}" role="option" aria-selected="true" data-testid="row-trips"`));
  assert.match(html, /role="group" aria-label="Pages"/);
  assert.ok(!html.includes("Keyboard shortcuts"), "outside a shell there is no list to open");
  assert.equal(draw(kit.CommandPalette, { ...PROPS, open: false }), "");
});

test("markup: inside a shell the list of shortcuts is an action; the list names the shell's keys and has the switch", () => {
  const { createElement } = require("react");
  const shell = draw(kit.ShellFrame, { sidebar: null, palette: () => createElement(kit.CommandPalette, PROPS) });
  assert.match(shell, /aria-label="Actions"[\s\S]*Keyboard shortcuts/);
  const own = [{ id: "p", keys: "Mod+K", label: "Search", group: "General", run: () => {} }];
  const help = draw(kit.ShortcutHelp, { open: true, onClose: () => {}, own });
  assert.match(help, /aria-label="Keyboard shortcuts"/);
  assert.match(help, /aria-label="Single-key shortcuts" data-testid="kit-single-keys" role="switch" aria-checked="true"/);
  assert.match(help, /<dt[^>]*>Search<\/dt><dd[^>]*>[\s\S]*?Ctrl<\/kbd><kbd[^>]*>K<\/kbd>/);
  assert.equal(draw(kit.ShortcutHelp, { open: false, onClose: () => {}, own }), "");
});

test("dialogs: a page's shortcut waits, one of a dialog runs while its dialog is the top one, \"any\" always", (t) => {
  let open = [];
  globalThis.document = { querySelector: () => open[0] ?? null, querySelectorAll: () => open };
  t.after(() => delete globalThis.document);
  const drawer = { name: "drawer" };
  const confirm = { name: "confirm" };
  const inside = (dialog) => ({ inDialog: { current: { closest: () => dialog } } });
  const runs = (s) => kit.shortcutReachable(s);
  assert.deepEqual([runs({}), runs(inside(null)), runs({ inDialog: "any" })], [true, true, true], "no dialog");
  open = [drawer];
  assert.deepEqual([runs({}), runs(inside(null)), runs(inside(drawer)), runs({ inDialog: "any" })], [false, false, true, true]);
  open = [drawer, confirm];
  assert.deepEqual([runs(inside(drawer)), runs(inside(confirm))], [false, true]);
});
