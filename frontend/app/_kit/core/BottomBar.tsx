// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/BottomBar.tsx
// AA-1297 — the phone's bottom bar (below 768 px) of an app shell: a few items of the sidebar and a Menu button that
// opens the drawer. Rendered in the `bottomNav` slot of a ShellFrame. An item is a ShellItem (core/sideNav.ts) with a
// 20 px icon; `trailing` is not shown.

import type { CSSProperties } from "react";
import { Menu } from "lucide-react";
import { BOTTOM_BAR_CSS } from "./appShell";
import { APP_SHELL_MESSAGES } from "./appShell.messages";
import { Pressable } from "./Buttons";
import { RECORD_MESSAGES } from "./record.messages";
import { useShell } from "./ShellFrame";
import { ItemLink } from "./SideNav";
import { itemCount, itemName, type ShellItem } from "./sideNav";
import { K, RADIUS, SPACE, TYPE, sans } from "./tokens";
import { useT } from "./useI18n";

export interface BottomBarProps {
  items: readonly ShellItem[];
  /** The id of the current item, null for none. */
  activeId: string | null;
  /** A bar in a box (the kit gallery): the page around it keeps no room for it. */
  embedded?: boolean;
  testId?: string;
}

export function BottomBar({ items, activeId, embedded = false, testId }: BottomBarProps) {
  const t = useT(APP_SHELL_MESSAGES);
  const shell = useShell();
  return (
    <>
      <style href="aa-kit-bottombar" precedence="default">{BOTTOM_BAR_CSS}</style>
      <nav data-kit-bottom={embedded ? "box" : "page"} data-testid={testId} aria-label={t("primaryMobile")} style={BAR_STYLE}>
        {items.map((item) => <BarItem key={item.id} item={item} active={item.id === activeId} />)}
        {shell && (
          <Pressable onClick={shell.openDrawer} aria-controls={shell.sidebarId} aria-expanded={shell.drawerOpen} style={cell(false)}>
            <Menu size={20} aria-hidden="true" />
            <span>{t("menu")}</span>
          </Pressable>
        )}
      </nav>
    </>
  );
}

function BarItem({ item, active }: { item: ShellItem; active: boolean }) {
  const newTab = useT(RECORD_MESSAGES)("newTab");
  const count = itemCount(item);
  return (
    <ItemLink
      open={item.open}
      href={item.href}
      aria-current={active ? "page" : undefined}
      aria-label={itemName(item, newTab)}
      title={item.title}
      data-testid={item.testId}
      style={cell(active)}
    >
      <span aria-hidden="true" style={{ display: "flex" }}>{item.icon}</span>
      <span>{item.label}</span>
      {/* After the label, drawn on the icon's corner: the visible words read "Review 12", as the name does. */}
      {" "}
      {count && <span style={BADGE_STYLE}>{count}</span>}
    </ItemLink>
  );
}

const BAR_STYLE: CSSProperties = {
  background: K.card, borderTop: `1px solid ${K.line}`, boxShadow: "0 -2px 12px rgba(0, 0, 0, 0.08)", fontFamily: sans,
};

function cell(active: boolean): CSSProperties {
  return {
    flex: 1, minWidth: 0, minHeight: 44, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center",
    gap: SPACE["2xs"], padding: `${SPACE.xs} ${SPACE["2xs"]}`, position: "relative", textDecoration: "none", textAlign: "center",
    color: active ? K.accentDeep : K.muted, fontFamily: sans, fontSize: TYPE.caption, fontWeight: active ? 600 : 500,
  };
}

// The 20 px icon is centred, so its right edge is the centre line + 10 px.
const BADGE_STYLE: CSSProperties = {
  position: "absolute", top: 4, left: "calc(50% + 4px)", display: "grid", placeItems: "center", boxSizing: "border-box",
  minWidth: 16, height: 16, padding: `0 ${SPACE.xs}`, borderRadius: RADIUS.pill, background: K.danger, color: K.onDanger,
  fontSize: TYPE.caption, fontWeight: 700,
};
