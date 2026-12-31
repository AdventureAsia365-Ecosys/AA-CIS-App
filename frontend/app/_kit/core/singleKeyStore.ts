// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/singleKeyStore.ts
// AA-1294 — the person's switch "Single-key shortcuts" (WCAG 2.1.4: a shortcut of one letter or sign can be turned off).
// On by default, kept in this browser. Same external store as sidebarStore.ts: the listener reads it at the key press, the
// `?` list through useSyncExternalStore; it is never handed through a context (a late hydrated part of the page would then
// differ from its server HTML, React error 418). With storage blocked the choice lasts as long as the page.

import { useSyncExternalStore } from "react";

export const SINGLE_KEYS_KEY = "aa_single_keys";

let memoryOff = false;
const listeners = new Set<() => void>();

export function readSingleKeys(): boolean {
  if (typeof window === "undefined") return true;
  try {
    return window.localStorage.getItem(SINGLE_KEYS_KEY) !== "off";
  } catch {
    return !memoryOff;
  }
}

export function setSingleKeys(on: boolean): void {
  memoryOff = !on;
  try {
    if (on) window.localStorage.removeItem(SINGLE_KEYS_KEY);
    else window.localStorage.setItem(SINGLE_KEYS_KEY, "off");
  } catch {
    /* storage blocked: memoryOff holds it */
  }
  for (const cb of listeners) cb();
}

function subscribe(cb: () => void): () => void {
  const onStorage = (e: StorageEvent) => {
    if (e.key === SINGLE_KEYS_KEY) cb();
  };
  listeners.add(cb);
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(cb);
    window.removeEventListener("storage", onStorage);
  };
}

/** The switch, for the component that draws it. */
export function useSingleKeys(): boolean {
  return useSyncExternalStore(subscribe, readSingleKeys, () => true);
}
