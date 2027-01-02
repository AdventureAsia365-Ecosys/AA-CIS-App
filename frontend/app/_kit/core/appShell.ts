// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/appShell.ts
// AA-1297 — the data of the kit top bar and bottom bar (core/ShellTopbar.tsx, core/BottomBar.tsx) and their CSS. As in
// sideNav.ts the app hands over finished data: texts in the UI language, only what this person may open.

import type { ReactNode } from "react";
import type { ShellItemOpen } from "./sideNav";

/** Where the person is: "<section> / <page>". A phone shows the page only. */
export interface ShellCrumb {
  section?: string | null;
  page: string;
}

/** One row of the account menu: a link (`open` as in ShellItem), or something the app runs (signing out). */
export type ShellAction = {
  id: string;
  label: string;
  icon: ReactNode;
  testId?: string;
} & ({ href: string; open?: ShellItemOpen; onSelect?: never } | { onSelect: () => void; href?: never; open?: never });

export interface ShellAccount {
  /** The person or the agency. "" while it loads: a placeholder stands in for it. */
  name: string;
  /** The line under the name in the menu (the role, the plan). */
  detail?: string | null;
  /** One or two letters in the avatar. */
  initials: string;
  actions: readonly ShellAction[];
  /** Under the actions, for what is not an action (a language form, legal links). */
  extra?: ReactNode;
}

/** A stored choice the top bar has a switch for. Every createThemeStore / createDensityStore store is one. */
export interface ShellChoice<T> {
  subscribe(cb: () => void): () => void;
  getSnapshot(): T;
  getServerSnapshot(): T;
  setChoice(choice: T): void;
}

// ── CSS ─────────────────────────────────────────────────────────────────────────────────────────────────────────
// What changes with the width, so the server HTML is right on a phone. The menu button follows the frame's own
// breakpoint (768 or 900); the rest is the phone's (below 768). Layout constants of the kit, not limits.
// wide-only and phone-only: the two places of the language and theme switches (ShellTopbar `phoneSwitches`).

const BAR = '[data-kit-top="bar"]';
const menuFrom = (bp: number) =>
  `@media (max-width: ${bp - 1}px) {
  [data-kit-shell-bp="${bp}"] > [data-kit-shell="column"] > ${BAR} > [data-kit-top="menu"] { display: flex; }
}`;

/** The bar on a phone. `bar` is its selector: the kit gallery shows this look in a box at every width. */
export const phoneTopbarCss = (bar: string) => `${bar} { gap: 8px; padding: 0 8px; }
  ${bar} > [data-kit-top="middle"] { display: none; }
  ${bar} > [data-kit-top="end"] { gap: 4px; margin-left: auto; }
  ${bar} [data-kit-top="search"], ${bar} [data-kit-top="crumb-root"], ${bar} [data-kit-top="account-name"] { display: none; }
  ${bar} [data-kit-top="search-icon"] { display: flex; }
  ${bar} [data-kit-top="wide-only"] { display: none; }
  ${bar} [data-kit-top="phone-only"] { display: grid; }`;

export const TOPBAR_CSS = `${BAR} {
  display: flex; align-items: center; gap: 16px; flex-shrink: 0; box-sizing: border-box; min-width: 0;
  height: 60px; padding: 0 24px; position: sticky; top: 0; z-index: 20;
}
${BAR} > [data-kit-top="menu"], ${BAR} [data-kit-top="search-icon"] { display: none; }
${BAR} [data-kit-top="search"] { display: flex; }
${BAR} > [data-kit-top="middle"] { flex: 1; min-width: 0; display: flex; justify-content: center; }
${BAR} > [data-kit-top="end"] { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
${BAR} [data-kit-top="avatar"]::before { content: attr(data-initials); }
${BAR} [data-kit-top="wide-only"] { display: contents; }
${BAR} [data-kit-top="phone-only"] { display: none; }
${menuFrom(768)}
${menuFrom(900)}
@media (max-width: 1023px) {
  ${BAR} [data-kit-top="density"] { display: none; }
}
@media (max-width: 1199px) {
  ${BAR} [data-kit-top="key"] { display: none; }
}
@media (max-width: 767px) {
  ${phoneTopbarCss(BAR)}
}`;

// --kit-bottom-inset: what sticks to the bottom of a page (SettingsPage) and a list that opens near it (Combobox) keep
// clear of the bar.
export const BOTTOM_BAR_CSS = `[data-kit-bottom] { display: none; }
@media (max-width: 767px) {
  [data-kit-bottom] {
    display: flex; position: fixed; left: 0; right: 0; bottom: 0; z-index: 900; height: 60px; box-sizing: border-box;
  }
  :root:has([data-kit-bottom="page"]) { --kit-bottom-inset: 60px; }
}`;
