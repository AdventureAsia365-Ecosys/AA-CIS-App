// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/sideNav.ts
// AA-1297 — the data of the kit sidebar (core/SideNav.tsx), its pure rules and its CSS. An app hands over finished
// data: labels in the UI language, only the items this person may open, one `activeId`. Core knows no route, role,
// session or router (root ADR 0016 decision 1); which item is active stays the app's rule (the longest match in CIS,
// `?tab=` in Booking).

import type { ReactNode } from "react";
import { navBadgeText } from "./NavGroup";
import type { ShellBreakpoint } from "./ShellFrame";

/** How an item opens. page: the app's own link (KitLinkProvider). app: a full load in this tab (another app's page).
 *  tab: a new tab. */
export type ShellItemOpen = "page" | "app" | "tab";

export interface ShellItem {
  /** Unique in the whole sidebar. */
  id: string;
  href: string;
  label: string;
  icon: ReactNode;
  open?: ShellItemOpen;
  /** Work waiting behind the item: a gold pill, a dot on the icon in the rail, added up on a folded group. */
  count?: number | null;
  /** The number in words, number first ("12 waiting"): it follows the label in the item's accessible name. Also names
   *  a number shown in `trailing`. */
  countLabel?: string;
  /** Something after the label (a quiet number, a state icon), in place of the arrow of an "app" or "tab" item. Hidden
   *  in the rail and not read out: say it in the label or in `countLabel`. */
  trailing?: ReactNode;
  /** The tooltip (default: the label). */
  title?: string;
  testId?: string;
}

export interface ShellSection {
  /** Stable, independent of the language: the stored fold state and the test ids use it (navGroupId). */
  id: string;
  /** null: no title, always open (a one-item group named like its item). */
  label: string | null;
  items: readonly ShellItem[];
  /** Pushed to the bottom of the list, under a line (Settings). */
  atBottom?: boolean;
  /** Default `nav-group-<id>`; the header is `<testId>-toggle`. */
  testId?: string;
}

/** The logo block: a link to the start page with two lines of text. */
export interface ShellBrand {
  href: string;
  name: string;
  /** The small line under it (the product). */
  detail: string;
  /** The link's accessible name. It starts with the visible words, name then detail (WCAG 2.5.3). */
  label: string;
  title?: string;
  testId?: string;
}

/** The sections in drawing order: the ones at the bottom last. */
export function orderSections(sections: readonly ShellSection[]): ShellSection[] {
  return [...sections.filter((s) => !s.atBottom), ...sections.filter((s) => s.atBottom)];
}

/** The section that holds the current item, null when none does. */
export function activeSectionId(sections: readonly ShellSection[], activeId: string | null): string | null {
  if (activeId === null) return null;
  return sections.find((s) => s.items.some((i) => i.id === activeId))?.id ?? null;
}

/** The pill's text, null without work waiting. */
export function itemCount(item: ShellItem): string | null {
  return item.count != null && item.count > 0 ? navBadgeText(item.count) : null;
}

/** The sum on a folded section's header, null for none. */
export function sectionCount(section: ShellSection): number | null {
  return section.items.reduce((sum, i) => sum + Math.max(0, i.count ?? 0), 0) || null;
}

/** The accessible name: every visible word in order (WCAG 2.5.3). Always set, because the rail hides the label. */
export function itemName(item: ShellItem, newTab: string): string {
  return [item.label, item.countLabel ?? itemCount(item), item.open === "tab" ? newTab : null].filter(Boolean).join(" ");
}

export type SectionGap = "first" | "tight" | "wide" | "bottom";

/** The space above a section. Two untitled ones in a row close up, so they read as rows; next to a titled one the full
 *  gap stays, so neither reads as the other's child. */
export function sectionGap(section: ShellSection, prev: ShellSection | undefined): SectionGap {
  if (section.atBottom && !prev?.atBottom) return "bottom";
  if (!prev) return "first";
  return section.label || prev.label ? "wide" : "tight";
}

// ── CSS ─────────────────────────────────────────────────────────────────────────────────────────────────────────
// Every part carries `data-kit-nav`. The rail keys on <html data-sidebar>, which each app's layout script sets before the
// first paint (sidebarStore.ts), so a collapsed sidebar never flashes wide. Layout constants of the kit, not limits.

/** Up to this width (px) a `forceRail` sidebar is the icon rail whatever is stored. */
export const FORCED_RAIL_MAX = 1199;   // technical-constant: a layout breakpoint, like the drawer's 768 and 900
const SIDE = '[data-kit-nav="side"]';

/** The icon rail's look for the sidebars `side` selects. !important: a part may carry an inline display. */
const railCss = (side: string) => `${side} { width: 68px; }
  ${side} [data-kit-nav="label"] { display: none !important; }
  ${side} [data-kit-nav="dot"] { display: grid; }
  ${side} [data-kit-nav="row"] { justify-content: center; }
  ${side} [data-kit-nav="section"][data-gap="tight"] { margin-top: 16px; }`;

function breakpointCss(bp: ShellBreakpoint): string {
  const side = `${SIDE}[data-kit-nav-bp="${bp}"]`;
  const forced = `${side}[data-kit-nav-force="true"]`;
  return `@media (max-width: ${bp - 1}px) {
  ${side} { width: 264px; }
  ${side} [data-kit-nav="collapse"] { display: none; }
  ${side} [data-kit-nav="close"] { display: inline-flex; }
}
@media (min-width: ${bp}px) {
  ${railCss(`html[data-sidebar="collapsed"] ${side}`)}
}
@media (min-width: ${bp}px) and (max-width: ${FORCED_RAIL_MAX}px) {
  ${railCss(forced)}
  ${forced} [data-kit-nav="collapse"] { display: none; }
}`;
}

// max-height: in a box (an embedded ShellFrame) the sidebar fills the box, not the screen.
export const SIDE_NAV_CSS = `${SIDE} {
  display: flex; flex-direction: column; gap: 24px; flex-shrink: 0; box-sizing: border-box; overflow: hidden;
  width: 236px; height: 100vh; max-height: 100%; padding: 22px 14px 24px; transition: width .18s ease;
}
${SIDE} [data-kit-nav="row"] {
  display: flex; align-items: center; gap: 10px; width: 100%; box-sizing: border-box; padding: 8px 10px; border-radius: 7px;
}
${SIDE} [data-kit-nav="dot"], ${SIDE} [data-kit-nav="close"] { display: none; }
${SIDE} [data-kit-nav="section"][data-gap="tight"] { margin-top: 6px; }
${SIDE} [data-kit-nav="section"][data-gap="wide"] { margin-top: 16px; }
${SIDE} [data-kit-nav="section"]:has(+ [data-gap="bottom"]) { padding-bottom: 12px; }
${SIDE} [data-kit-nav="section"][data-gap="bottom"] {
  margin-top: auto; padding-top: 8px; border-top: 1px solid color-mix(in srgb, var(--aa-side-text) 10%, transparent);
}
${breakpointCss(768)}
${breakpointCss(900)}
@media (prefers-reduced-motion: reduce) { ${SIDE} { transition: none; } }`;
