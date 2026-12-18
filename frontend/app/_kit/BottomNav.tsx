"use client";
// app/_kit/BottomNav.tsx
// AA-752 — phone (< 768px) bottom navigation: Overview (or My work, AA-1156) · Review (badge) · Master · Jobs · Menu.
// Fixed to the bottom, hidden ≥ 768px (the `.aa-bottom-nav` media query in globals.css). Each
// target is ≥ 44px tall; the active item is gold. "Menu" (AA-1431: was "More") opens the off-canvas drawer,
// which holds only the role's tabs.
// AA-883 — items are filtered by role (lib/rbac.ts canSeePage, same rule as the sidebar), so a
// reviewer / content user no longer gets Overview and Jobs buttons that only redirect them away.
// AA-1230 (S300 audit K-1, K-3): the items are links (next/link), and the Review count sits after the label in the DOM
// (drawn on the icon's corner), so the visible words read "Review 12" and the name "Review 12 waiting" holds them in
// order (WCAG 2.5.3 label in name; the count used to come first and the name was only "Review").

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Gauge, ClipboardList, Inbox, Library, ListChecks, Menu } from "lucide-react";
import { K, SPACE, TYPE } from "./core/tokens";
import { navActive, useNavLabel } from "./adminNav";
import { useT } from "./core/useI18n";
import { SHELL_MESSAGES } from "./shell.messages";
import { useReviewPendingCount } from "./useReviewPendingCount";
import { useAdminIdentity } from "./useAdminIdentity";
import { useRoleTabs } from "./useRoleTabs";
import { canSeePage } from "@/lib/rbac";

// AA-1156 / AA-1190: My work (AA-1254: Today) first for every role that lands there (admin included); Overview only for
// a role that may open Overview but not Today (none of the built-in roles today: admin reaches it from the Today rows).
const ITEMS = [
  { href: "/admin/today", label: "Today", icon: Inbox },
  { href: "/admin/overview", label: "Overview", icon: Gauge, unlessCanSee: "/admin/today" },
  { href: "/admin/review", label: "Review", icon: ClipboardList, badge: true },
  { href: "/admin/master-content", label: "Master", icon: Library },
  { href: "/admin/jobs", label: "Jobs", icon: ListChecks },
] as const;

export function BottomNav({ onOpenMore }: { onOpenMore: () => void }) {
  const pathname = usePathname();
  const { role } = useAdminIdentity();
  const tabs = useRoleTabs();   // AA-1431: a page outside the role's tabs is left out
  const items = ITEMS.filter((it) =>
    canSeePage(role, it.href, tabs) && !("unlessCanSee" in it && canSeePage(role, it.unlessCanSee, tabs)));

  // Same query (key + request) as the Sidebar badge — see useReviewPendingCount.
  const pending = useReviewPendingCount();
  const t = useT(SHELL_MESSAGES);
  const navLabel = useNavLabel();

  return (
    <nav className="aa-bottom-nav" data-testid="admin-bottom-nav" aria-label={t("primaryMobile")}>
      {items.map((it) => {
        const Icon = it.icon;
        const active = navActive({ href: it.href }, pathname);
        const label = navLabel(it.label);
        const count = "badge" in it && it.badge && pending ? (pending > 99 ? "99+" : String(pending)) : null;
        return (
          <Link
            key={it.href}
            href={it.href}
            aria-current={active ? "page" : undefined}
            aria-label={count ? t("navItemCount", label, count) : undefined}
            style={bnBtn(active)}
          >
            <Icon size={20} aria-hidden="true" />
            <span style={{ fontSize: TYPE.caption, fontWeight: active ? 600 : 500 }}>{label}</span>
            {count && " "}
            {count && <span data-testid="bottom-nav-badge" style={bnBadge}>{count}</span>}
          </Link>
        );
      })}
      <button onClick={onOpenMore} aria-label={t("moreNavigation")} style={bnBtn(false)}>
        <Menu size={20} />
        <span style={{ fontSize: TYPE.caption, fontWeight: 500 }}>{t("more")}</span>
      </button>
    </nav>
  );
}

function bnBtn(active: boolean): React.CSSProperties {
  return {
    flex: 1, minHeight: 44, display: "flex", flexDirection: "column", alignItems: "center",
    justifyContent: "center", gap: SPACE["2xs"], border: "none", background: "transparent",
    cursor: "pointer", color: active ? K.accentDeep : K.muted, padding: "6px 2px",
    position: "relative", textDecoration: "none",
  };
}

// On the icon's top right corner, where it sat when it was the icon's child (top -5, right -8): the 20 px icon is
// centred, so its right edge is the centre line + 10 px; in the 60 px bar the icon starts 11 px down.
const bnBadge: React.CSSProperties = {
  position: "absolute", top: 6, left: "calc(50% + 4px)",
  background: K.danger, color: K.onDanger,
  borderRadius: 999, fontSize: 8.5, fontWeight: 700,
  minWidth: 14, height: 14, display: "grid", placeItems: "center", padding: "0 3px",
};
