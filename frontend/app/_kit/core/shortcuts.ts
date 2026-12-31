// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/shortcuts.ts
// AA-1294 — the rules of the kit's keyboard shortcuts, without React or the DOM: which key press is which shortcut, when
// a press belongs to the text being typed, what the `?` list shows, and the registry a shell keeps. The one listener and
// the hooks are in useShortcuts.tsx, the switch for single keys in singleKeyStore.ts.
//
// No imports but types: lib/reviewKeys.ts takes `inTextField` from here and runs without a bundler in its test.

import type { RefObject } from "react";

export interface Shortcut {
  id: string;
  /** One key as the browser names it ("j", "[", "?"), or "Mod+<key>": Ctrl on Windows and Linux, ⌘ on a Mac. */
  keys: string;
  /** What it does, in the page's language: the line of the `?` list. */
  label: string;
  /** The heading it stands under in the list. */
  group: string;
  run: () => void;
  /** Under an open dialog no shortcut runs. A shortcut OF a dialog names an element inside it here and runs while that
   *  dialog is the top one. "any" runs under every dialog: `run` then decides itself. */
  inDialog?: RefObject<Element | null> | "any";
  /** Also while the focus is in a text field. Counts only with "Mod+": a plain key there is text. */
  allowInFields?: boolean;
}

type KeyTarget = { tagName?: string; isContentEditable?: boolean } | null;

/** The part of a KeyboardEvent the rules read. */
export interface KeyPress {
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey?: boolean;
  isComposing?: boolean;
  defaultPrevented?: boolean;
  target?: unknown;
}

const MOD = "Mod+";
const hasMod = (keys: string) => keys.startsWith(MOD);

/** A key typed into a text field (or an editable element) belongs to that field. */
export function inTextField(target: KeyTarget): boolean {
  if (!target) return false;
  return !!target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName ?? "");
}

/** Is this press these keys? In either case; Ctrl or ⌘ down if and only if the keys say Mod. */
export function keyMatches(keys: string, e: Pick<KeyPress, "key" | "ctrlKey" | "metaKey">): boolean {
  const key = hasMod(keys) ? keys.slice(MOD.length) : keys;
  return (e.ctrlKey || e.metaKey) === hasMod(keys) && e.key.toLowerCase() === key.toLowerCase();
}

/** The keys of the command palette. */
export const PALETTE_KEYS = "Mod+K";

/** The modifier shortcut that toggles the palette (⌘K on a Mac, Ctrl K elsewhere). */
export function isPaletteShortcut(e: { key: string; metaKey: boolean; ctrlKey: boolean }): boolean {
  return keyMatches(PALETTE_KEYS, e);
}

export interface PickRules {
  /** The person's switch: off = no key without Ctrl or ⌘ does anything. */
  singleKeys: boolean;
  /** Whether the open dialogs let this shortcut run. */
  reachable: (s: Shortcut) => boolean;
}

/** The shortcut a press runs, or null: the key stays the page's own. The last one registered wins. */
export function pickShortcut(list: readonly Shortcut[], e: KeyPress, rules: PickRules): Shortcut | null {
  // Alt writes signs on many keyboards, and an input method uses plain keys for its own text.
  if (e.defaultPrevented || e.isComposing || e.altKey) return null;
  const typing = inTextField((e.target ?? null) as KeyTarget);
  const allowed = (s: Shortcut) => (hasMod(s.keys) ? !typing || !!s.allowInFields : !typing && rules.singleKeys);
  return list.findLast((s) => keyMatches(s.keys, e) && allowed(s) && rules.reachable(s)) ?? null;
}

export interface ShortcutGroup { title: string; items: Shortcut[] }

/** The `?` list: one line per key (the shortcut that wins it), under its group, in the order they were registered. */
export function shortcutGroups(list: readonly Shortcut[]): ShortcutGroup[] {
  const winner = new Map(list.map((s) => [s.keys.toLowerCase(), s]));
  const groups = new Map<string, Shortcut[]>();
  for (const s of list) {
    if (winner.get(s.keys.toLowerCase()) === s) groups.set(s.group, [...(groups.get(s.group) ?? []), s]);
  }
  return [...groups].map(([title, items]) => ({ title, items }));
}

/** The keys as they are printed on the keyboard: "Mod+K" is "Ctrl" "K", or "⌘" "K" on a Mac. */
export function keyCaps(keys: string, mac: boolean): string[] {
  const key = (hasMod(keys) ? keys.slice(MOD.length) : keys).toUpperCase();
  return hasMod(keys) ? [mac ? "⌘" : "Ctrl", key] : [key];
}

/** What the components on the page offer right now, by the component that offers it. */
export interface Registry<T> {
  /** The items of one owner, in the place it first took. */
  put: (owner: string, items: readonly T[]) => void;
  drop: (owner: string) => void;
  /** The items with their latest handlers: read it when a key or a row is used. */
  current: () => T[];
  /** The items to draw: the same array until something visible changes. Its handlers may be of an older render. */
  shown: () => readonly T[];
  subscribe: (cb: () => void) => () => void;
}

/** `face` = everything of an item that is drawn, so a new handler alone draws nothing again. */
export function createRegistry<T>(face: (item: T) => unknown): Registry<T> {
  const owners = new Map<string, readonly T[]>();
  const listeners = new Set<() => void>();
  let shown: readonly T[] = [];
  let shownFace = "[]";
  const current = () => [...owners.values()].flat();
  function changed() {
    const items = current();
    const next = JSON.stringify(items.map(face));
    if (next === shownFace) return;
    shown = items;
    shownFace = next;
    for (const cb of listeners) cb();
  }
  return {
    put(owner, items) {
      owners.set(owner, items);
      changed();
    },
    drop(owner) {
      owners.delete(owner);
      changed();
    },
    current,
    shown: () => shown,
    subscribe(cb) {
      listeners.add(cb);
      return () => void listeners.delete(cb);
    },
  };
}
