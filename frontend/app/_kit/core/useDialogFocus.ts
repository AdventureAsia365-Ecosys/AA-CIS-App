// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/useDialogFocus.ts
// AA-1293 — the focus of a kit Modal that is opened from anywhere on the page (the command palette, the list of
// shortcuts): Tab stays inside, and closing gives the focus back to where it was, unless something else has taken it (an
// action that focuses a field). Call it in a component that exists only while the dialog is open.

import { useLayoutEffect, type RefObject } from "react";
import { focusables, isTopDialog, trapTarget } from "./Drawer";

/** `inside`: any element of the dialog's body. */
export function useDialogFocus(inside: RefObject<HTMLElement | null>): void {
  // A layout effect: it notes the opener before the Modal moves the focus (an effect), and gives the focus back before a
  // drawer the same step opens notes ITS opener.
  useLayoutEffect(() => {
    const opener = document.activeElement;
    const dialog = inside.current?.closest<HTMLElement>('[role="dialog"]');
    if (!dialog) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Tab" || !isTopDialog(dialog)) return;
      const stops = focusables(dialog);
      const to = trapTarget(stops.length, stops.indexOf(document.activeElement as HTMLElement), e.shiftKey);
      if (to === null) return;
      e.preventDefault();
      stops[to]?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      const now = document.activeElement;
      const free = !now || now === document.body || dialog.contains(now);
      if (free && opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, [inside]);
}
