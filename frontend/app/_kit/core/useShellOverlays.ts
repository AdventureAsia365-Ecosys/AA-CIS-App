// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/useShellOverlays.ts
// AA-1293 / AA-1294 — the two overlays every ShellFrame has, the command palette and the list of shortcuts, and the keys
// that open them: Ctrl K / ⌘K and `?`. An embedded shell has the overlays and no keys.

import { useCallback, useMemo, useState } from "react";
import { KIT_MESSAGES } from "./kit.messages";
import { PALETTE_KEYS, type Shortcut } from "./shortcuts";
import { useT } from "./useI18n";
import { dialogOpen } from "./useShortcuts";

export interface ShellOverlays {
  paletteOpen: boolean;
  openPalette: () => void;
  closePalette: () => void;
  togglePalette: () => void;
  shortcutsOpen: boolean;
  openShortcuts: () => void;
  closeShortcuts: () => void;
  /** The shell's own shortcuts. */
  keys: Shortcut[];
}

export function useShellOverlays(hasPalette: boolean, embedded: boolean): ShellOverlays {
  const t = useT(KIT_MESSAGES);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const openPalette = useCallback(() => setPaletteOpen(true), []);
  const closePalette = useCallback(() => setPaletteOpen(false), []);
  const togglePalette = useCallback(() => setPaletteOpen((v) => !v), []);
  const openShortcuts = useCallback(() => setShortcutsOpen(true), []);
  const closeShortcuts = useCallback(() => setShortcutsOpen(false), []);

  const keys = useMemo<Shortcut[]>(() => {
    if (embedded) return [];
    const group = t("shortcutsGeneral");
    const list: Shortcut = { id: "kit.shortcuts", keys: "?", label: t("shortcutsShow"), group, run: openShortcuts };
    if (!hasPalette) return [list];
    const palette: Shortcut = {
      id: "kit.palette", keys: PALETTE_KEYS, label: t("shortcutsPalette"), group, allowInFields: true,
      // "any": the key closes the palette's own dialog. Under another dialog it is still taken and does nothing, or the
      // browser would move the focus to its address bar.
      inDialog: "any",
      run: () => {
        const free = !dialogOpen();
        setPaletteOpen((v) => !v && free);
      },
    };
    return [palette, list];
  }, [embedded, hasPalette, openShortcuts, t]);

  return { paletteOpen, openPalette, closePalette, togglePalette, shortcutsOpen, openShortcuts, closeShortcuts, keys };
}
