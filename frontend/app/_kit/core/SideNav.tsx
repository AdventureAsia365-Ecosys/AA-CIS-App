// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/SideNav.tsx
// AA-1297 — the one sidebar of every app shell, drawn from data (core/sideNav.ts): the brand link, folding sections,
// the items with one active, the Collapse button and the 68 px icon rail. The look is the CIS admin's (S308 v2).
// Rendered in the `sidebar` slot of a ShellFrame, as its only child: a followed link closes the phone drawer, and the
// drawer has a close button.
//
// Slots, for what only one app has: `top` under the brand (an agency card), `foot` above Collapse (a staff card). A part
// of a slot that the rail has no room for carries data-kit-nav="label".
//
// The rail and the drawer are CSS (sideNav.ts), so they are right before hydration. React adds what CSS cannot: in the
// rail every section is open and has no header.

import type { CSSProperties, ReactNode } from "react";
import { ArrowUpRight, ChevronsLeft, ChevronsRight, X } from "lucide-react";
import { LOGO_SRC } from "./brand";
import { IconButton, Pressable } from "./Buttons";
import { KIT_MESSAGES } from "./kit.messages";
import { KitLink, type KitLinkProps } from "./KitLink";
import { NavGroup } from "./NavGroup";
import { RECORD_MESSAGES } from "./record.messages";
import { useShell, type ShellBreakpoint } from "./ShellFrame";
import {
  FORCED_RAIL_MAX, SIDE_NAV_CSS, activeSectionId, itemCount, itemName, orderSections, sectionCount, sectionGap,
  type ShellBrand, type ShellItem, type ShellSection,
} from "./sideNav";
import { SIDE_NAV_MESSAGES } from "./sideNav.messages";
import { K, RADIUS, SPACE, TYPE, alpha, sans, serif } from "./tokens";
import { useHydrated } from "./useHydrated";
import { useT } from "./useI18n";
import { useMediaQuery } from "./useMediaQuery";
import { useShortcuts } from "./useShortcuts";
import { useNavGroups, useSidebarCollapsed } from "./useSidebar";

export interface SideNavProps {
  brand: ShellBrand;
  /** What this person may open, labels translated. */
  sections: readonly ShellSection[];
  /** The id of the current item, null for none. */
  activeId: string | null;
  /** Names the app's stored fold state ("cis-admin", "booking", "agency"). */
  navScope: string;
  top?: ReactNode;
  foot?: ReactNode;
  /** The ShellFrame's `drawerBelow`. */
  drawerBelow?: ShellBreakpoint;
  /** Always the icon rail from `drawerBelow` up to 1199 px. */
  forceRail?: boolean;
  /** Names the sidebar and its menu when a page has two (default "Sidebar" and "Primary"). */
  label?: string;
  testIds?: { side?: string; nav?: string; collapse?: string };
  /** Extra data-* hooks on the sidebar (an app's existing tests). */
  sideProps?: Record<`data-${string}`, string | undefined>;
}

/** Which state the width and the stored choice give. `canFold`: the Collapse button and `[` change something. */
function useRail(drawerBelow: ShellBreakpoint, forceRail: boolean) {
  const [collapsed, setCollapsed] = useSidebarCollapsed();
  const drawer = useMediaQuery(`(max-width: ${drawerBelow - 1}px)`);
  const narrow = useMediaQuery(`(max-width: ${FORCED_RAIL_MAX}px)`);
  const forced = forceRail && narrow;
  return { collapsed, toggle: () => setCollapsed(!collapsed), rail: !drawer && (collapsed || forced), canFold: !drawer && !forced };
}

export function SideNav({
  brand, sections, activeId, navScope, top, foot, drawerBelow = 768, forceRail = false, label, testIds = {}, sideProps,
}: SideNavProps) {
  const t = useT(SIDE_NAV_MESSAGES);
  const general = useT(KIT_MESSAGES)("shortcutsGeneral");
  const hydrated = useHydrated();
  const { collapsed, toggle, rail, canFold } = useRail(drawerBelow, forceRail);
  useShortcuts(canFold ? [{ id: "kit.sidebar", keys: "[", label: t("sidebarKey"), group: general, run: toggle }] : []);

  return (
    <>
      <style href="aa-kit-side-nav" precedence="default">{SIDE_NAV_CSS}</style>
      <aside
        {...sideProps}
        data-kit-nav="side"
        data-kit-nav-bp={String(drawerBelow)}
        data-kit-nav-force={forceRail ? "true" : undefined}
        data-collapsed={collapsed ? "true" : "false"}
        data-hydrated={hydrated ? "true" : undefined}
        data-testid={testIds.side}
        aria-label={label ?? t("sidebar")}
        style={{ background: K.sideBg, color: K.sideText, fontFamily: sans }}
      >
        <BrandRow brand={brand} />
        {top}
        <nav aria-label={label ?? t("primary")} data-testid={testIds.nav} style={NAV_STYLE}>
          <Sections sections={orderSections(sections)} activeId={activeId} navScope={navScope} rail={rail} />
        </nav>
        {foot}
        <div data-kit-nav="collapse">
          <Pressable
            data-kit-nav="row"
            onClick={toggle}
            testId={testIds.collapse}
            title={collapsed ? t("expandSidebarKey") : t("collapseSidebarKey")}
            aria-label={collapsed ? t("expandSidebar") : t("collapseSidebar")}
            style={{ ...ROW_STYLE, display: "flex", color: K.sideText2, fontSize: TYPE.caption }}
          >
            {collapsed ? <ChevronsRight size={16} /> : <ChevronsLeft size={16} />}
            <span data-kit-nav="label">{t("collapse")}</span>
          </Pressable>
        </div>
      </aside>
    </>
  );
}

// Only the list scrolls; the brand, the slots and Collapse stay in view. A thin scrollbar for the dark surface.
const NAV_STYLE: CSSProperties = {
  flex: "1 1 auto", minHeight: 0, overflowY: "auto", overflowX: "hidden", display: "flex", flexDirection: "column",
  scrollbarWidth: "thin", scrollbarColor: `${alpha(K.sideText, 18)} transparent`,
};

const ROW_STYLE: CSSProperties = {
  width: "100%", boxSizing: "border-box", padding: "8px 10px", borderRadius: 7, textDecoration: "none",
  fontFamily: sans, fontSize: TYPE.small,
};

const LABEL_STYLE: CSSProperties = { flex: 1, minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" };

function BrandRow({ brand }: { brand: ShellBrand }) {
  const t = useT(SIDE_NAV_MESSAGES);
  const shell = useShell();
  return (
    <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, paddingBottom: SPACE.lg, borderBottom: `1px solid ${alpha(K.sideText, 10)}` }}>
      <KitLink
        href={brand.href}
        onClick={shell?.closeDrawer}
        data-kit-nav="row"
        data-testid={brand.testId}
        title={brand.title}
        aria-label={brand.label}
        style={{ flex: 1, minWidth: 0, textDecoration: "none" }}
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={LOGO_SRC} alt="" width={38} height={24} style={{ width: 38, height: "auto", flexShrink: 0, display: "block" }} />
        <span data-kit-nav="label" style={{ flex: 1, minWidth: 0 }}>
          <span style={{ display: "block", fontFamily: serif, fontSize: TYPE.body, fontWeight: 500, color: K.sideTitle, letterSpacing: "-0.01em", lineHeight: 1.2 }}>
            {brand.name}
          </span>
          {/* The space keeps the two lines two words in the visible text, as in the link's name (WCAG 2.5.3). */}
          {" "}
          <span style={{ display: "block", fontSize: TYPE.caption, textTransform: "uppercase", letterSpacing: "0.18em", color: K.accent, fontWeight: 600, marginTop: 1 }}>
            {brand.detail}
          </span>
        </span>
      </KitLink>
      {shell && (
        <span data-kit-nav="close">
          <IconButton label={t("closeMenu")} variant="plain" onClick={shell.closeDrawer} style={{ color: K.sideText }}>
            <X size={18} />
          </IconButton>
        </span>
      )}
    </div>
  );
}

function Sections({ sections, activeId, navScope, rail }: {
  sections: readonly ShellSection[]; activeId: string | null; navScope: string; rail: boolean;
}) {
  const current = activeSectionId(sections, activeId);
  // Core knows no route, so the current item stands for it: a current section folded by hand opens again when the
  // current item changes.
  const groups = useNavGroups(navScope, current, activeId ?? "");
  return sections.map((s, i) => (
    <div key={s.id} data-kit-nav="section" data-gap={sectionGap(s, sections[i - 1])}>
      <NavGroup
        id={s.id}
        label={s.label}
        open={groups.isOpen(s.id)}
        onToggle={() => groups.toggle(s.id)}
        rail={rail}
        active={s.id === current}
        badge={sectionCount(s)}
        testId={s.testId}
        headerProps={{ "data-kit-nav": "label" }}
      >
        {s.items.map((item) => <NavItem key={item.id} item={item} active={item.id === activeId} />)}
      </NavGroup>
    </div>
  ));
}

/** The link of one item by how it opens: the app's own link, or a plain <a> (a full load here, or a new tab). */
function ItemLink({ open = "page", ...props }: KitLinkProps & { open?: ShellItem["open"] }) {
  if (open === "page") return <KitLink {...props} />;
  const { children, ...rest } = props;
  return <a {...rest} {...(open === "tab" ? { target: "_blank", rel: "noopener noreferrer" } : null)}>{children}</a>;
}

/** S308 v2: the active item is a gold tint with a 3 px gold bar and a gold label (sideActiveText, 8.7:1). */
const ACTIVE: CSSProperties = { background: alpha(K.accent, 18), color: K.sideActiveText, fontWeight: 600 };
const IDLE: CSSProperties = { background: "transparent", color: K.sideText, fontWeight: 500 };

function NavItem({ item, active }: { item: ShellItem; active: boolean }) {
  const newTab = useT(RECORD_MESSAGES)("newTab");
  const shell = useShell();
  const count = itemCount(item);
  const leaves = item.open === "app" || item.open === "tab";
  const trailing = item.trailing ?? (leaves ? <ArrowUpRight size={12} /> : null);
  return (
    <ItemLink
      open={item.open}
      href={item.href}
      onClick={shell?.closeDrawer}
      aria-current={active ? "page" : undefined}
      aria-label={itemName(item, newTab)}
      title={item.title ?? item.label}
      data-kit-nav="row"
      data-kit-nav-open={item.open ?? "page"}
      data-testid={item.testId}
      style={{ ...ROW_STYLE, ...(active ? ACTIVE : IDLE), position: "relative", transition: "background .15s, color .15s" }}
    >
      {active && (
        <span aria-hidden="true" style={{ position: "absolute", left: 0, top: 6, bottom: 6, width: 3, background: K.accent, borderRadius: "0 3px 3px 0" }} />
      )}
      <span style={{ flexShrink: 0, position: "relative", display: "flex" }}>
        {/* Only the icon is quiet: the count over it keeps its contrast. */}
        <span style={{ display: "flex", opacity: active ? 1 : 0.75 }}>{item.icon}</span>
        {count && <span data-kit-nav="dot" style={DOT_STYLE}>{count}</span>}
      </span>
      <span data-kit-nav="label" style={LABEL_STYLE}>{item.label}</span>
      {/* The space keeps the label and what follows two words in the visible text ("Review 12"). */}
      {" "}
      {trailing != null && (
        <span data-kit-nav="label" aria-hidden="true" style={{ flexShrink: 0, opacity: 0.75, display: "flex" }}>{trailing}</span>
      )}
      {count && <span data-kit-nav="label" style={PILL_STYLE}>{count}</span>}
    </ItemLink>
  );
}

const GOLD: CSSProperties = {
  background: K.accent, color: "var(--aa-on-accent)", borderRadius: RADIUS.pill, fontWeight: 700, placeItems: "center",
};
/** The count on the icon, in the rail only (its display is in the CSS). */
const DOT_STYLE: CSSProperties = {
  ...GOLD, position: "absolute", top: -4, right: -6, fontSize: 9, minWidth: 15, height: 15, padding: "0 3px",
};
const PILL_STYLE: CSSProperties = {
  ...GOLD, display: "grid", fontSize: TYPE.caption, minWidth: 18, height: 16, padding: "0 5px", flexShrink: 0,
};
