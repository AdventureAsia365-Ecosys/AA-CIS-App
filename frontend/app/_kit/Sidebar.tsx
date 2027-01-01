"use client";
// app/_kit/Sidebar.tsx
// AA-752 — the admin shell sidebar. Navy panel in both themes (--aa-side-* tokens). The logo is a
// link to /admin/overview; the nav groups/items/roles come from adminNav.tsx.
// Collapse/expand via the chevron button and the `[` key (a kit shortcut, AA-1294); collapsed = a
// 68px icon rail with tooltips (title + aria-label). The active item gets a gold rail + tinted bg.
// The Review Queue item shows the pending count (useReviewPendingCount: one query shared with the
// BottomNav, 180 s; badge hidden on error). Collapsed state is read via useSyncExternalStore (useSidebarCollapsed) — no
// setState-in-effect, no flash.
//
// Collapse presentation is CSS-driven off `data-collapsed` on the <aside> (the labels/group titles
// are always in the DOM, hidden by the `.aa-sidebar-label` / `.aa-sidebar-group-title` rules in
// globals.css). This lets the phone drawer (always `data-collapsed="false"` under the media query)
// render full labels regardless of the desktop collapsed state.
//
// AA-883 (S241 admin console) — below the nav, an "Apps" block links to the other apps from lib/apps.ts (new tab each),
// with one icon per app so the collapsed rail tells them apart.
//
// S264 — the titled groups fold through the kit NavGroup + useNavGroups (core, scope "cis-admin"): folded unless the
// user opened them, the group holding the current page always open on arrival. A folded group shows the Review Queue
// count on its header. One-item groups named like their item have no header and stay open. The icon rail shows every
// item, folded or not.
//
// AA-1039 R6 slice 1 (S266, root ADR 0019 d13) — seven groups (Home, Tenants, AA Catalogue, Tenant content QA,
// AI & spend, Writing Lab, Platform) from lib/adminIa.ts; the two foldable sections of S241 (Platform / CIS Content)
// and the footer Settings entry are gone (Settings is in AA Catalogue). Hrefs nest (/admin/tenants and
// /admin/tenants/agencies), so the active item is the longest match (adminNav isActiveEntry), never two at once.
//
// AA-1037 (root ADR 0019 d9): the Trade group's items are pages of Booking admin; they open in the same tab (adminNav
// followExternal, a full page load) with the arrow mark of an outside link, and are never the active item.
//
// AA-1230 (S300 audit K-3): the logo and every nav item are links (next/link; an outside page a plain <a>, a same-tab
// full load), not buttons that push the router, so staff can middle-click, Ctrl-click or copy a nav item's link. A click
// still closes the phone drawer (onNavigate).
//
// AA-1390 (root ADR 0025 decision 6): the Apps entry of Booking shows how many items wait there for the signed-in person,
// the kit total of the same rows Today shows (lib/peerRows.ts). The sidebar is on every page, so it never asks: it shows
// the answer Today already has in this tab (no number before that), "–" when that answer is not known, never a guessed 0.

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ArrowUpRight, CalendarCheck, ChevronsLeft, ChevronsRight, Map as MapIcon } from "lucide-react";
import { LOGO_SRC } from "./core/brand";
import { activeGroup, isActiveEntry, visibleGroups, type NavEntry, type NavGroup } from "./adminNav";
import { APP_LINKS, type AppId, type AppLink } from "@/lib/apps";
import { useNavGroups, useSidebarCollapsed } from "./core/useSidebar";
import { NavGroup as KitNavGroup } from "./core/NavGroup";
import { navGroupId } from "./core/sidebarStore";
import { useHydrated } from "./core/useHydrated";
import { useAdminIdentity } from "./useAdminIdentity";
import { useRoleTabs } from "./useRoleTabs";
import { landingPage } from "@/lib/rbac";
import { bookingTotal } from "@/lib/peerRows";
import { useTodayPeers } from "./useTodayPeers";
import { useReviewPendingCount } from "./useReviewPendingCount";
import { useNavLabel } from "./adminNav";
import { useT } from "./core/useI18n";
import { KIT_MESSAGES } from "./core/kit.messages";
import { useShortcuts } from "./core/useShortcuts";
import { SHELL_MESSAGES } from "./shell.messages";
import { K, alpha, sans, serif, SPACE, TYPE } from "./core/tokens";

export function Sidebar({ onNavigate, drawerOpen = false }: { onNavigate?: () => void; drawerOpen?: boolean }) {
  const pathname = usePathname();
  const { role } = useAdminIdentity();
  const [collapsed, setCollapsed] = useSidebarCollapsed();
  // AA-834 — e2e hook: `data-hydrated="true"` appears only once the toggle handlers are live.
  const hydrated = useHydrated();
  const t = useT(SHELL_MESSAGES);

  const general = useT(KIT_MESSAGES)("shortcutsGeneral");   // the shell's own heading in the `?` list
  useShortcuts([{ id: "cis.sidebar", keys: "[", label: t("sidebarKey"), group: general, run: () => setCollapsed(!collapsed) }]);

  // Review Queue pending count — shared with the BottomNav (one key, one request).
  const pending = useReviewPendingCount();
  // What waits in Booking, from the answer Today has (AA-1390): read only, this never asks.
  const inBooking = bookingTotal(useTodayPeers(false));

  // The 68px icon rail: desktop collapsed. The phone drawer always shows the full panel (globals.css),
  // whatever the stored desktop state, so folding works there as on the expanded desktop sidebar.
  const rail = collapsed && !drawerOpen;

  // The role's groups, and the group holding the current page (always open on arrival).
  const tabs = useRoleTabs();   // AA-1431: only the role's tabs, never folded elsewhere
  const groups = visibleGroups(role, tabs);
  const current = activeGroup(pathname);
  const navGroups = useNavGroups("cis-admin", current ? navGroupId(current.label) : null, pathname);

  // A click on a nav link closes the phone drawer; the link itself navigates (next/link, or a full load outside CIS).
  const navigated = () => onNavigate?.();

  return (
    <aside
      className="aa-admin-sidebar aa-shell-sidebar"
      data-testid="admin-sidebar"
      data-collapsed={collapsed ? "true" : "false"}
      data-hydrated={hydrated ? "true" : undefined}
      style={{
        width: collapsed ? 68 : 236, flexShrink: 0,
        background: "var(--aa-side-bg)", color: "var(--aa-side-text)",
        padding: "22px 14px 24px",
        display: "flex", flexDirection: "column", gap: SPACE.xl,
        // AA-1131 (S283 UI audit): the brand and the Collapse toggle stay in view; only the nav and the app links
        // between them scroll (the whole aside used to scroll, so on a short screen Collapse sat below the fold).
        height: "100vh", overflow: "hidden",
        transition: "width .18s ease",
      }}
    >
      {/* Brand → the role's landing page (AA-1190: My work for most roles; a fixed Overview redirected the others) */}
      <div style={{ paddingBottom: SPACE.lg, borderBottom: "1px solid rgba(255,255,255,0.07)" }}>
        <Link
          href={landingPage(role)}
          onClick={navigated}
          data-testid="sidebar-logo"
          title={t("logoTitle")}
          aria-label={t("logoAria")}
          style={{
            display: "flex", alignItems: "center", gap: 10, width: "100%",
            background: "none", border: "none", cursor: "pointer", padding: 0, textDecoration: "none",
          }}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={LOGO_SRC} alt="" width={38} height={24}
            style={{ width: 38, height: "auto", flexShrink: 0, display: "block" }} />
          <span className="aa-sidebar-label" style={{ flex: 1, minWidth: 0, textAlign: "left" }}>
            <span style={{ display: "block", fontFamily: serif, fontSize: TYPE.body, fontWeight: 500, color: "var(--aa-side-title)", letterSpacing: "-0.01em", lineHeight: 1.2 }}>
              Adventure Asia
            </span>
            {/* A space between the two lines: without it the visible text reads "Adventure AsiaCIS Admin" and the
                button's name ("Adventure Asia CIS Admin — …") does not hold it (WCAG 2.5.3, axe
                label-content-name-mismatch). The logo's alt is empty: the words beside it already say it. */}
            {" "}
            <span style={{ display: "block", fontSize: TYPE.caption, textTransform: "uppercase" as const, letterSpacing: "0.18em", color: K.accent, fontWeight: 600, marginTop: 1 }}>
              {t("adminSubtitle")}
            </span>
          </span>
        </Link>
      </div>

      <div data-testid="sidebar-scroll" style={{
        flex: "1 1 auto", minHeight: 0, overflowY: "auto", overflowX: "hidden",
        // A thin, dark-surface scrollbar (the page's global light track would be a white strip on the sidebar).
        scrollbarWidth: "thin", scrollbarColor: "rgba(255,255,255,0.18) transparent",
        display: "flex", flexDirection: "column", gap: SPACE.xl,
      }}>
        {/* Nav — AA-1039: the seven groups of lib/adminIa.ts */}
        <nav data-testid="admin-nav" style={{ flex: "1 0 auto", display: "flex", flexDirection: "column" }}>
          {groups.map((group, i) => {
            const id = navGroupId(group.label);
            return (
              <NavGroupBlock key={group.label} group={group} pathname={pathname} pending={pending} onNavigate={navigated}
                open={navGroups.isOpen(id)} onToggle={() => navGroups.toggle(id)} rail={rail}
                spaceAbove={groupSpaceAbove(group, groups[i - 1], rail)} />
            );
          })}
        </nav>

        {/* AA-883 — the other apps of the ecosystem (lib/apps.ts), each in a new tab. */}
        <div data-testid="sidebar-apps" style={{ display: "flex", flexDirection: "column", gap: 1 }}>
          <div className="aa-sidebar-group-title" style={groupTitleStyle}>{t("appsTitle")}</div>
          {APP_LINKS.map((a) => <AppLinkItem key={a.id} app={a} waiting={a.id === "booking" ? inBooking : undefined} />)}
        </div>
      </div>

      {/* Collapse toggle (pinned: outside the scrolling part) */}
      <div style={{ display: "flex", flexDirection: "column", gap: 10, flex: "none" }}>
        <button
          onClick={() => setCollapsed(!collapsed)}
          data-testid="sidebar-collapse"
          title={collapsed ? t("expandSidebarKey") : t("collapseSidebarKey")}
          aria-label={collapsed ? t("expandSidebar") : t("collapseSidebar")}
          style={{
            display: "flex", alignItems: "center", gap: 10, width: "100%",
            padding: "8px 10px", borderRadius: 7, border: "none",
            background: "transparent", color: "var(--aa-side-text2)", cursor: "pointer",
            fontSize: TYPE.caption, fontFamily: sans,
          }}
        >
          {collapsed ? <ChevronsRight size={16} /> : <ChevronsLeft size={16} />}
          <span className="aa-sidebar-label">{t("collapse")}</span>
        </button>
      </div>
    </aside>
  );
}

// AA-1199: the same title as the kit NavGroup header (12 px, light tracking, side-text2; side-text3 was 3.21:1 at 9.5 px).
const groupTitleStyle: React.CSSProperties = {
  fontSize: TYPE.caption, textTransform: "uppercase", letterSpacing: "0.04em",
  color: K.sideText2, padding: "0 10px 8px", fontWeight: 600,
};

// A one-item group named like its item (Overview, Tenants, Jobs) needs no title over it.
function groupHasTitle(group: NavGroup): boolean {
  return !(group.items.length === 1 && group.items[0].label === group.label);
}

// Vertical rhythm (S241 UI verify: untitled one-item groups sat ~51px apart vs 37px inside a group).
// Only two untitled groups in a row close up to a 6px nudge, so they read as rows (≈42px pitch), not as islands.
// Any group next to a TITLED group keeps the full 16px break, so it never reads as that group's child. The first
// group sits right under the brand block. In the icon rail the titles are hidden, so every group gets 16.
function groupSpaceAbove(group: NavGroup, prev: NavGroup | undefined, rail: boolean): number {
  if (!prev) return 0;
  if (rail) return 16;
  return groupHasTitle(prev) || groupHasTitle(group) ? 16 : 6;
}

function NavGroupBlock({ group, pathname, pending, onNavigate, spaceAbove, open, onToggle, rail }: {
  group: NavGroup; pathname: string; pending: number | null | undefined; onNavigate: () => void;
  spaceAbove: number; open: boolean; onToggle: () => void; rail: boolean;
}) {
  const navLabel = useNavLabel();
  const badgeOf = (n: NavEntry) => (n.href === "/admin/review" && pending ? pending : undefined);
  const total = group.items.reduce((sum, n) => sum + (badgeOf(n) ?? 0), 0);
  return (
    <KitNavGroup
      id={navGroupId(group.label)}
      label={groupHasTitle(group) ? navLabel(group.label) : null}
      open={open}
      onToggle={onToggle}
      rail={rail}
      active={group.items.some((n) => isActiveEntry(n, pathname))}
      badge={total || null}
      style={{ marginTop: spaceAbove }}
    >
      {group.items.map((n) => (
        <NavItem
          key={n.href}
          entry={n}
          active={isActiveEntry(n, pathname)}
          badge={badgeOf(n)}
          onClick={onNavigate}
        />
      ))}
    </KitNavGroup>
  );
}

const APP_ICON: Record<AppId, React.ReactNode> = {
  booking: <CalendarCheck size={15} />,
  tripplanner: <MapIcon size={15} />,
};

const APP_TEXT: Record<AppId, { label: "appBookingLabel" | "appTripplannerLabel"; hint: "appBookingHint" | "appTripplannerHint" }> = {
  booking: { label: "appBookingLabel", hint: "appBookingHint" },
  tripplanner: { label: "appTripplannerLabel", hint: "appTripplannerHint" },
};

/** One app of the Apps list. `waiting`: its number for this person; null = not known ("–"), undefined = no number. */
function AppLinkItem({ app, waiting }: { app: AppLink; waiting?: number | null }) {
  const t = useT(SHELL_MESSAGES);
  const text = APP_TEXT[app.id];
  const label = text ? t(text.label) : app.label;
  const name = waiting === undefined ? label : waiting === null ? t("appCountUnknown", label) : t("appCount", label, waiting);
  return (
    <a
      href={app.href}
      target={app.external ? "_blank" : undefined}
      rel={app.external ? "noopener noreferrer" : undefined}
      title={text ? t(text.hint) : app.hint}
      aria-label={t("opensNewTab", name)}
      data-testid={`sidebar-app-${app.id}`}
      style={{
        display: "flex", alignItems: "center", gap: 10, width: "100%",
        padding: "7px 10px", borderRadius: 7, textDecoration: "none",
        color: "var(--aa-side-text2)", fontSize: TYPE.small, fontWeight: 500, fontFamily: sans,
      }}
    >
      <span style={{ flexShrink: 0, opacity: 0.75, display: "flex" }}>{APP_ICON[app.id]}</span>
      <span className="aa-sidebar-label" style={{ flex: 1, minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
        {label}
      </span>
      {app.external && (
        <span className="aa-sidebar-label" aria-hidden="true" style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: SPACE.sm }}>
          {waiting !== undefined && (
            <span data-testid={`sidebar-app-count-${app.id}`} style={{ fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>
              {waiting ?? "–"}
            </span>
          )}
          <ArrowUpRight size={12} style={{ opacity: 0.6 }} />
        </span>
      )}
    </a>
  );
}

/** S308 v2: the active item is a gold tint with a 3px gold bar and a gold label (K.sideActiveText, 8.7:1). */
function navItemLook(active: boolean): React.CSSProperties {
  return active
    ? { background: alpha(K.accent, 18), color: K.sideActiveText, fontWeight: 600 }
    : { background: "transparent", color: "var(--aa-side-text)", fontWeight: 500 };
}

/** AA-1230: a nav item is a link: next/link inside CIS, a plain <a> for another app's page (a same-tab full load). */
function NavAnchor({ external, href, ...rest }: { external?: boolean; href: string } & React.ComponentProps<"a">) {
  return external ? <a href={href} {...rest} /> : <Link href={href} {...rest} />;
}

function NavItem({ entry, active, badge, onClick }: {
  entry: NavEntry; active: boolean; badge?: number; onClick: () => void;
}) {
  const accent = K.accent;
  const t = useT(SHELL_MESSAGES);
  const label = useNavLabel()(entry.label);
  const badgeText = badge == null ? null : badge > 99 ? "99+" : String(badge);
  // The name holds every visible word in order (WCAG 2.5.3): the label, then the pending count when there is one
  // ("Review 12 waiting"). The aria-label stays because the icon rail hides the label text.
  const name = badgeText == null ? label : t("navItemCount", label, badgeText);
  return (
    <NavAnchor
      external={entry.external}
      href={entry.href}
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      data-external={entry.external ? "true" : undefined}
      data-href={entry.external ? entry.href : undefined}
      title={label}
      aria-label={name}
      style={{
        display: "flex", alignItems: "center", gap: 10, width: "100%",
        padding: "8px 10px", borderRadius: 7, border: "none", textDecoration: "none", boxSizing: "border-box",
        ...navItemLook(active),
        fontSize: TYPE.small, cursor: "pointer",
        textAlign: "left" as const, fontFamily: sans, position: "relative",
        transition: "background .15s, color .15s",
      }}
    >
      {active && (
        <span style={{ position: "absolute", left: 0, top: 6, bottom: 6, width: 3, background: accent, borderRadius: "0 3px 3px 0" }} />
      )}
      <span style={{ flexShrink: 0, opacity: active ? 1 : 0.75, position: "relative", display: "flex" }}>
        {entry.icon}
        {/* Collapsed badge — a small dot on the icon (shown only when the rail is collapsed). */}
        {badge != null && (
          <span className="aa-sidebar-badge-dot" style={{
            position: "absolute", top: -4, right: -6,
            background: K.accent, color: "var(--aa-on-accent)",
            borderRadius: 999, fontSize: 9, fontWeight: 700,
            minWidth: 15, height: 15, display: "none", placeItems: "center", padding: "0 3px",
          }}>{badgeText}</span>
        )}
      </span>
      <span className="aa-sidebar-label" style={{ flex: 1, minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
        {label}
      </span>
      {entry.external && (
        <span className="aa-sidebar-label" aria-hidden="true" style={{ flexShrink: 0, opacity: 0.6, display: "flex" }}>
          <ArrowUpRight size={12} />
        </span>
      )}
      {/* A space keeps the label and the count two words ("Review 12", not "Review12") for the name check. */}
      {badge != null && " "}
      {badge != null && (
        <span className="aa-sidebar-badge-pill" style={{
          background: K.accent, color: "var(--aa-on-accent)",
          borderRadius: 999, fontSize: TYPE.caption, fontWeight: 700,
          minWidth: 18, height: 16, display: "grid", placeItems: "center",
          padding: "0 5px", flexShrink: 0,
        }}>{badgeText}</span>
      )}
    </NavAnchor>
  );
}
