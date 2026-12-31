// frontend/lib/kitShortcuts.test.mjs — AA-1294: the kit's keyboard shortcuts (core/shortcuts.ts): which press is which
// shortcut, text fields and input methods, the switch for single keys, a clash, the `?` list, the registry; and what the
// ShellFrame renders. Dialogs, the real listener and the switch in a browser: tests/e2e/admin-routes/shortcuts.spec.ts
// and tests/e2e/visual/kit-palette.spec.ts. Run: npm run test:unit
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
  createRegistry, isPaletteShortcut, keyCaps, keyMatches, pickShortcut, shortcutGroups,
} from "../app/_kit/core/shortcuts.ts";

const CORE = fileURLToPath(new URL("../app/_kit/core", import.meta.url));
const BODY = { tagName: "BODY" };
const press = (key, over = {}) => ({ key, ctrlKey: false, metaKey: false, altKey: false, target: BODY, ...over });
const shortcut = (keys, over = {}) => ({ id: keys, keys, label: keys, group: "Page", run: () => {}, ...over });
const OPEN = { singleKeys: true, reachable: () => true };
const pick = (list, e, rules = {}) => pickShortcut(list, e, { ...OPEN, ...rules })?.id ?? null;

test("a key matches in either case, and Mod means Ctrl or the Mac key", () => {
  assert.equal(keyMatches("j", press("J")), true);
  assert.equal(keyMatches("?", press("?")), true);
  assert.equal(keyMatches("j", press("k")), false);
  assert.equal(keyMatches("Mod+K", press("k", { ctrlKey: true })), true);
  assert.equal(keyMatches("Mod+K", press("K", { metaKey: true })), true);
  assert.equal(keyMatches("Mod+K", press("k")), false);
  assert.equal(keyMatches("k", press("k", { ctrlKey: true })), false, "a browser shortcut is not the single key");
  assert.equal(isPaletteShortcut(press("k", { ctrlKey: true })), true);
});

test("a text field keeps its keys; only a Mod shortcut that asks for it runs there", () => {
  const list = [shortcut("j"), shortcut("a", { allowInFields: true }), shortcut("Mod+K", { allowInFields: true }), shortcut("Mod+S")];
  for (const target of [{ tagName: "INPUT" }, { tagName: "TEXTAREA" }, { tagName: "SELECT" }, { tagName: "DIV", isContentEditable: true }]) {
    assert.equal(pick(list, press("j", { target })), null);
    assert.equal(pick(list, press("a", { target })), null, "a plain key is text, whatever the shortcut says");
    assert.equal(pick(list, press("s", { target, ctrlKey: true })), null);
    assert.equal(pick(list, press("k", { target, ctrlKey: true })), "Mod+K");
  }
  assert.equal(pick(list, press("j", { target: { tagName: "BUTTON" } })), "j");
  assert.equal(pick(list, press("j", { target: null })), "j");
});

test("a handled key, Alt and the keys of an input method run nothing", () => {
  const list = [shortcut("j"), shortcut("Mod+K")];
  for (const over of [{ defaultPrevented: true }, { altKey: true }, { isComposing: true }]) {
    assert.equal(pick(list, press("j", over)), null, JSON.stringify(over));
    assert.equal(pick(list, press("k", { ...over, ctrlKey: true })), null, JSON.stringify(over));
  }
});

test("the switch off stops every key without Mod, the list's own ? too", () => {
  const list = [shortcut("j"), shortcut("?"), shortcut("Mod+K")];
  for (const key of ["j", "?"]) assert.equal(pick(list, press(key), { singleKeys: false }), null, key);
  assert.equal(pick(list, press("k", { metaKey: true }), { singleKeys: false }), "Mod+K");
});

test("the last one registered wins a clash, among those the open dialogs let run", () => {
  const list = [shortcut("j", { id: "page" }), shortcut("j", { id: "drawer" })];
  assert.equal(pick(list, press("j")), "drawer");
  assert.equal(pick(list, press("j"), { reachable: (s) => s.id === "page" }), "page");
  assert.equal(pick(list, press("j"), { reachable: () => false }), null);
});

test("the ? list: one line per key, the one that runs, under its heading in the order of registration", () => {
  const groups = shortcutGroups([
    shortcut("j", { id: "old" }), shortcut("[", { group: "Menu" }), shortcut("J", { id: "new" }), shortcut("k"),
  ]);
  assert.deepEqual(groups.map((g) => [g.title, g.items.map((s) => s.id)]), [["Menu", ["["]], ["Page", ["new", "k"]]]);
  assert.deepEqual(shortcutGroups([]), []);
});

test("keys are printed as on the keyboard", () => {
  assert.deepEqual(keyCaps("Mod+K", false), ["Ctrl", "K"]);
  assert.deepEqual(keyCaps("Mod+K", true), ["⌘", "K"]);
  assert.deepEqual([keyCaps("j", true), keyCaps("?", false)], [["J"], ["?"]]);
});

test("the registry draws again only for a visible change, and always hands out the latest handler", () => {
  const registry = createRegistry((s) => [s.id, s.label]);
  let drawn = 0;
  const stop = registry.subscribe(() => { drawn += 1; });
  const say = [];
  registry.put("a", [{ id: "x", label: "One", run: () => say.push("old") }]);
  assert.equal(drawn, 1);
  const shown = registry.shown();
  registry.put("a", [{ id: "x", label: "One", run: () => say.push("new") }]);
  assert.equal(drawn, 1, "a new handler alone");
  assert.equal(registry.shown(), shown, "the same array, or useSyncExternalStore would draw without end");
  registry.current()[0].run();
  assert.deepEqual(say, ["new"]);

  registry.put("b", [{ id: "y", label: "Two" }]);
  registry.put("a", [{ id: "x", label: "Uno" }]);
  assert.deepEqual(registry.shown().map((s) => s.label), ["Uno", "Two"], "an owner keeps its place");
  registry.drop("a");
  assert.deepEqual(registry.current().map((s) => s.id), ["y"]);
  assert.equal(drawn, 4);
  stop();
  registry.drop("b");
  assert.equal(drawn, 4);
});

test("one listener for the shortcuts in the kit core, and an embedded shell has none", () => {
  const src = (name) => readFileSync(join(CORE, name), "utf8");
  assert.match(src("useShortcuts.tsx"), /if \(!listen\) return;\s+const onKey/);
  assert.match(src("ShellFrame.tsx"), /<ShortcutProvider own=\{keys\} listen=\{!embedded\}>/);
  assert.match(src("useShellOverlays.ts"), /if \(embedded\) return \[\];/);
  const pickers = readdirSync(CORE).filter((n) => /\.tsx?$/.test(n) && /\bpickShortcut\(/.test(src(n)));
  assert.deepEqual(pickers.sort(), ["shortcuts.ts", "useShortcuts.tsx"]);
  assert.ok(!/isPaletteShortcut\(/.test(src("ShellFrame.tsx")), "the palette key goes through the registry");
});
