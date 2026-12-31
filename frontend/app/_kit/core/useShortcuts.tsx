// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/useShortcuts.tsx
// AA-1293 / AA-1294 — what a page adds to the shell around it: keyboard shortcuts (`useShortcuts`) and palette actions
// (`usePaletteActions`). ShellFrame mounts the ShortcutProvider, which holds both registries and the ONE keydown listener.
//
// Call the hooks in a component rendered INSIDE the ShellFrame. The app's own shell component renders the frame, so its
// body is outside: a hook there does nothing, like a hook on a page without a shell.
//
// The app decides who gets what: it leaves out a shortcut or an action the person's role does not have (core knows no
// role), and leaves the list empty while the page is busy. The API stays the authority.

import { createContext, useContext, useEffect, useId, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import type { PaletteAction } from "./commandPalette";
import { isTopDialog } from "./Drawer";
import { createRegistry, pickShortcut, type Registry, type Shortcut } from "./shortcuts";
import { readSingleKeys } from "./singleKeyStore";

const DIALOG = '[role="dialog"], [role="alertdialog"]';

/** Is any dialog open on the page? */
export function dialogOpen(): boolean {
  return document.querySelector(DIALOG) !== null;
}

/** Do the open dialogs let this shortcut run? */
export function shortcutReachable({ inDialog }: Pick<Shortcut, "inDialog">): boolean {
  if (inDialog === "any") return true;
  const own = inDialog?.current?.closest(DIALOG);
  return own ? isTopDialog(own) : !dialogOpen();
}

interface Registries { shortcuts: Registry<Shortcut>; actions: Registry<PaletteAction> }

const createRegistries = (): Registries => ({
  shortcuts: createRegistry((s) => [s.id, s.keys, s.label, s.group]),
  actions: createRegistry((a) => [a.id, a.label, a.keywords, a.href, a.external, a.shortcut]),
});

const RegistryContext = createContext<Registries | null>(null);

/** `own`: the shell's keys, which no page can take over. `listen` false (a shell in a box): no key does anything. */
export function ShortcutProvider({ own, listen, children }: {
  own: readonly Shortcut[]; listen: boolean; children: ReactNode;
}) {
  const [registries] = useState(createRegistries);
  const latestOwn = useRef(own);
  useEffect(() => {
    latestOwn.current = own;
  });
  useEffect(() => {
    if (!listen) return;
    const onKey = (e: KeyboardEvent) => {
      const all = [...registries.shortcuts.current(), ...latestOwn.current];
      const hit = pickShortcut(all, e, { singleKeys: readSingleKeys(), reachable: shortcutReachable });
      if (!hit) return;
      e.preventDefault();
      hit.run();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [listen, registries]);
  return <RegistryContext.Provider value={registries}>{children}</RegistryContext.Provider>;
}

function useRegistered<T>(registry: Registry<T> | undefined, items: readonly T[]) {
  const owner = useId();
  useEffect(() => {
    registry?.put(owner, items);   // every render: the handlers of the latest one run
  });
  useEffect(() => () => registry?.drop(owner), [registry, owner]);
}

/** Keyboard shortcuts for as long as this component is on the page. They run, and stand in the `?` list. */
export function useShortcuts(list: readonly Shortcut[]): void {
  useRegistered(useContext(RegistryContext)?.shortcuts, list);
}

/** Actions of the command palette for as long as this component is on the page. */
export function usePaletteActions(list: readonly PaletteAction[]): void {
  useRegistered(useContext(RegistryContext)?.actions, list);
}

const NONE: readonly never[] = [];
const noSubscribe = () => () => {};

function useShown<T>(registry: Registry<T> | undefined): readonly T[] {
  return useSyncExternalStore(registry?.subscribe ?? noSubscribe, registry?.shown ?? (() => NONE), () => NONE);
}

/** The shortcuts the pages registered, for the `?` list. */
export function useShownShortcuts(): readonly Shortcut[] {
  return useShown(useContext(RegistryContext)?.shortcuts);
}

/** The registered palette actions to draw, and the latest one by its id to run. */
export function useShownActions(): { shown: readonly PaletteAction[]; latest: (id: string) => PaletteAction | undefined } {
  const registry = useContext(RegistryContext)?.actions;
  return { shown: useShown(registry), latest: (id) => registry?.current().findLast((a) => a.id === id) };
}
