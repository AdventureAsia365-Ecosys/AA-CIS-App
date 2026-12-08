"use client";
// app/_kit/BottomNav.tsx
// AA-752 — phone (< 768px) bottom navigation: Overview (or My work, AA-1156) · Review (badge) · Master · Jobs · More.
// Fixed to the bottom, hidden ≥ 768px (the `.aa-bottom-nav` media query in globals.css). Each
// target is ≥ 44px tall; the active item is gold. "More" opens the existing off-canvas drawer.
// AA-883 — items are filtered by role (lib/rbac.ts canSeePage, same rule as the sidebar), so a
// reviewer / content user no longer gets Overview and Jobs buttons that only redirect them away.

import { useRouter, usePathname } from "next/navigation";
import { Gauge, ClipboardList, Inbox, Library, ListChecks, Menu } from "lucide-react";
import { K, SPACE, TYPE } from "./core/tokens";
import { navActive, useNavLabel } from "./adminNav";
import { useT } from "./core/useI18n";
import { SHELL_MESSAGES } from "./shell.messages";
import { useReviewPendingCount } from "./useReviewPendingCount";
import { useAdminIdentity } from "./useAdminIdentity";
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
  const router = useRouter();
  const pathname = usePathname();
  const { role } = useAdminIdentity();
  const items = ITEMS.filter((it) =>
    canSeePage(role, it.href) && !("unlessCanSee" in it && canSeePage(role, it.unlessCanSee)));

  // Same query (key + request) as the Sidebar badge — see useReviewPendingCount.
  const pending = useReviewPendingCount();
  const t = useT(SHELL_MESSAGES);
  const navLabel = useNavLabel();

  return (
    <nav className="aa-bottom-nav" data-testid="admin-bottom-nav" aria-label={t("primaryMobile")}>
      {items.map((it) => {
        const Icon = it.icon;
        const active = navActive({ href: it.href }, pathname);
        const showBadge = "badge" in it && it.badge && pending;
        return (
          <button
            key={it.href}
            onClick={() => router.push(it.href)}
            aria-current={active ? "page" : undefined}
            aria-label={navLabel(it.label)}
            style={bnBtn(active)}
          >
            <span style={{ position: "relative", display: "flex" }}>
              <Icon size={20} />
              {showBadge ? (
                <span style={bnBadge}>{pending! > 99 ? "99+" : pending}</span>
              ) : null}
            </span>
            <span style={{ fontSize: TYPE.caption, fontWeight: active ? 600 : 500 }}>{navLabel(it.label)}</span>
          </button>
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
  };
}

const bnBadge: React.CSSProperties = {
  position: "absolute", top: -5, right: -8,
  background: K.danger, color: K.onDanger,
  borderRadius: 999, fontSize: 8.5, fontWeight: 700,
  minWidth: 14, height: 14, display: "grid", placeItems: "center", padding: "0 3px",
};
