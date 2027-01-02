// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/AppShell.tsx
// AA-1297 — the whole app shell from one config: the ShellFrame with the SideNav, the ShellTopbar and, with
// `bottomItems`, the phone BottomBar. An app passes its menu, identity and actions; its palette, banners and footer stay
// slots of the ShellFrame. Reference: AA-CIS-App docs/context/kit-app-shell.md.
// KitLinkProvider goes around the AppShell, or every menu link is a full page load.

import type { ReactNode } from "react";
import { BottomBar } from "./BottomBar";
import { ShellFrame, type ShellFrameProps } from "./ShellFrame";
import { ShellTopbar, type ShellTopbarProps } from "./ShellTopbar";
import { SideNav, type SideNavProps } from "./SideNav";
import type { ShellItem } from "./sideNav";

export interface AppShellProps
  extends Omit<ShellFrameProps, "sidebar" | "topbar" | "bottomNav" | "appName">,
    Omit<SideNavProps, "top" | "foot" | "label" | "drawerBelow" | "testIds">,
    Omit<ShellTopbarProps, "testIds"> {
  /** The product's name in the browser tab. */
  appName: string;
  /** Under the brand, and above Collapse (SideNav `top` and `foot`). */
  sidebarTop?: ReactNode;
  sidebarFoot?: ReactNode;
  /** Names the sidebar when a page has two. */
  navLabel?: string;
  /** The phone's bottom bar, with the ids of the sidebar's items (`activeId` marks both). Without them, no bar. */
  bottomItems?: readonly ShellItem[];
  testIds?: SideNavProps["testIds"] & ShellTopbarProps["testIds"] & { bottom?: string };
}

export function AppShell({
  appName, brand, sections, activeId, navScope, forceRail, sideProps, sidebarTop, sidebarFoot, navLabel,
  crumb, searchLabel, tools, theme, density, langSwitch, phoneSwitches, account, bottomItems, testIds, embedded, children, ...frame
}: AppShellProps) {
  return (
    <ShellFrame
      {...frame}
      embedded={embedded}
      // A shell in a box does not name the browser tab.
      appName={embedded ? undefined : appName}
      sidebar={
        <SideNav
          brand={brand} sections={sections} activeId={activeId} navScope={navScope} forceRail={forceRail} sideProps={sideProps}
          top={sidebarTop} foot={sidebarFoot} label={navLabel} drawerBelow={frame.drawerBelow} testIds={testIds}
        />
      }
      topbar={
        <ShellTopbar
          crumb={crumb} searchLabel={searchLabel} tools={tools} theme={theme} density={density} langSwitch={langSwitch}
          phoneSwitches={phoneSwitches} account={account} testIds={testIds}
        />
      }
      bottomNav={bottomItems && <BottomBar items={bottomItems} activeId={activeId} embedded={embedded} testId={testIds?.bottom} />}
    >
      {children}
    </ShellFrame>
  );
}
