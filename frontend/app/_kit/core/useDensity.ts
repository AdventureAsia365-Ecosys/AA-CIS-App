// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/useDensity.ts
// AA-1295 — React binding for a density store (core/density.ts), safe with the React Compiler (useSyncExternalStore, no
// setState in an effect). Styles do not need it: they read the --aa-density-* variables. It is for the switch.

import { useSyncExternalStore } from "react";
import type { Density, DensityStore } from "./density";

/** The density that applies and the setter of the person's choice. */
export function useDensity(store: DensityStore): [Density, (d: Density) => void] {
  return [useSyncExternalStore(store.subscribe, store.getSnapshot, store.getServerSnapshot), store.setChoice];
}
