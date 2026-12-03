"use client";
// app/_kit/Topbar.tsx
// AA-752 — the admin shell topbar (60px, on every admin page). Left: breadcrumb (<Section> / <page>;
// AA-883: the nav section, Platform or CIS Content, "Admin" for pages outside the nav).
// Centre: the global search trigger (a pill that opens the ⌘K palette, with a ⌘K / Ctrl K hint).
// Right: the language switch (AA-994: EN | VI, the only one in the admin), theme switch (moved from the sidebar),
// notifications bell + dropdown (moved as-is), and the account menu (avatar initial + name → Settings, Security (AA-1366), Sign out — the existing admin-logout). No
// environment label.
//
// S241 (Vercel Fluid CPU): the unread count is a react-query poll every 120 s (was a window
// setInterval every 30 s that also ran in hidden tabs — 17.8k proxied calls in 13 days, S240 audit).
// Hidden tabs pause (refetchIntervalInBackground false) and refetch on focus when stale.
//
// AA-994: the shell's own text comes from shell.messages.ts (EN / VI). The breadcrumb's page and section names come
// from adminNav (swept with the nav).

import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter, usePathname } from "next/navigation";
import { Search, Bell, Sun, Moon, Monitor, Settings, LogOut, ChevronDown, Menu as MenuIcon, ShieldCheck } from "lucide-react";
import { K, sans, serif, alpha, SPACE, TYPE } from "./core/tokens";
import { RBAC_MESSAGES } from "@/lib/rbac.messages";
import { useThemeChoice } from "./useTheme";
import type { ThemeChoice } from "./theme";
import { isReadOnlyRole, isStaffRole } from "@/lib/rbac";
import { useAdminIdentity } from "./useAdminIdentity";
import { pageSection, pageTitle, useNavLabel } from "./adminNav";
import { LOGIN_PATH, logoutNavigationTarget } from "@/lib/staffLogout";
import { useFormat, useT } from "./core/useI18n";
import { LangSwitch } from "./core/LangSwitch";
import { SHELL_MESSAGES } from "./shell.messages";

interface Notif {
  id: number; event_type: string; title: string; message: string;
  entity_type: string; entity_id: string; is_read: boolean; created_at: string;
}

export function Topbar({ onOpenSearch, onOpenMenu }: { onOpenSearch: () => void; onOpenMenu: () => void }) {
  const t = useT(SHELL_MESSAGES);
  const pathname = usePathname();
  const navLabel = useNavLabel();
  const title = navLabel(pageTitle(pathname));
  const sectionLabel = pageSection(pathname);
  const section = sectionLabel ? navLabel(sectionLabel) : t("admin");
  const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

  return (
    <header
      className="aa-topbar"
      style={{
        height: 60, flexShrink: 0, background: K.card, borderBottom: `1px solid ${K.line}`,
        display: "flex", alignItems: "center", gap: SPACE.lg, padding: `0 ${SPACE.xl}`,
        position: "sticky", top: 0, zIndex: 20, fontFamily: sans, minWidth: 0,
      }}
    >
      {/* Mobile hamburger — opens the drawer (< 768px only). */}
      <button
        className="aa-topbar-menu"
        onClick={onOpenMenu}
        aria-label={t("openMenu")}
        style={{
          display: "none", alignItems: "center", justifyContent: "center",
          width: 40, height: 40, borderRadius: 8, border: "none",
          background: "transparent", color: K.ink3, cursor: "pointer", flexShrink: 0,
        }}
      >
        <MenuIcon size={20} />
      </button>

      {/* Breadcrumb (truncates when space is tight). */}
      <div className="aa-topbar-crumb" style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0, flexShrink: 1, overflow: "hidden" }}>
        <span className="aa-topbar-crumb-root" style={{ fontSize: TYPE.small, color: K.muted2, flexShrink: 0 }}>{section}</span>
        <span className="aa-topbar-crumb-root" style={{ fontSize: TYPE.small, color: K.muted2, flexShrink: 0 }}>/</span>
        <span style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{title}</span>
      </div>

      {/* Search trigger (full pill on desktop) */}
      <button
        className="aa-topbar-search"
        onClick={onOpenSearch}
        aria-label={t("openSearch")}
        style={{
          display: "flex", alignItems: "center", gap: SPACE.sm, maxWidth: 420, flex: 1,
          minWidth: 0, margin: "0 auto", padding: "7px 12px", borderRadius: 999,
          border: `1px solid ${K.line}`, background: K.bg, color: K.muted,
          cursor: "pointer", fontFamily: sans, fontSize: TYPE.small,
        }}
      >
        <Search size={15} style={{ flexShrink: 0 }} />
        <span style={{ flex: 1, textAlign: "left", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {t("searchPlaceholder")}
        </span>
        <kbd style={{
          fontSize: TYPE.caption, color: K.muted, border: `1px solid ${K.line}`, borderRadius: 6,
          padding: "1px 6px", background: K.card, flexShrink: 0,
        }}>{isMac ? "⌘K" : "Ctrl K"}</kbd>
      </button>

      {/* Spacer so the right cluster stays right-aligned on mobile (where the pill is hidden). */}
      <span className="aa-topbar-spacer" style={{ display: "none", flex: 1 }} />

      {/* Search icon (mobile only) */}
      <button
        className="aa-topbar-search-icon"
        onClick={onOpenSearch}
        aria-label={t("search")}
        style={{
          display: "none", alignItems: "center", justifyContent: "center",
          width: 40, height: 40, borderRadius: 8, border: "none",
          background: "transparent", color: K.ink3, cursor: "pointer", flexShrink: 0,
        }}
      >
        <Search size={18} />
      </button>

      {/* Right cluster */}
      <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
        <span className="aa-topbar-lang"><LangSwitch ariaLabel={t("language")} /></span>
        <span className="aa-topbar-theme"><ThemeToggle /></span>
        <span className="aa-topbar-notif"><Notifications /></span>
        <AccountMenu />
      </div>
    </header>
  );
}

// ── Theme switch (moved from AdminSidebar) ──────────────────────────────────
const THEME_OPTIONS: { key: ThemeChoice; label: "themeLight" | "themeDark" | "themeSystem"; icon: React.ReactNode }[] = [
  { key: "light", label: "themeLight", icon: <Sun size={16} /> },
  { key: "dark", label: "themeDark", icon: <Moon size={16} /> },
  { key: "system", label: "themeSystem", icon: <Monitor size={16} /> },
];

function ThemeToggle() {
  const t = useT(SHELL_MESSAGES);
  const [choice, setChoice] = useThemeChoice();
  const i = Math.max(0, THEME_OPTIONS.findIndex((o) => o.key === choice));
  const cur = THEME_OPTIONS[i];
  const next = THEME_OPTIONS[(i + 1) % THEME_OPTIONS.length];
  return (
    <button
      onClick={() => setChoice(next.key)}
      title={t("themeTitle", t(cur.label), t(next.label))}
      aria-label={t("themeAria", t(cur.label), t(next.label))}
      style={{
        display: "flex", alignItems: "center", justifyContent: "center",
        width: 36, height: 36, borderRadius: 8, border: "none",
        background: "transparent", cursor: "pointer",
        color: choice === "system" ? K.muted : K.accent,
      }}
    >
      {cur.icon}
    </button>
  );
}

// ── Notifications (moved from AdminSidebar) ─────────────────────────────────
const NOTIF_COUNT_KEY = ["admin-notifications-count"] as const;
const NOTIF_POLL_MS = 120_000;

async function fetchUnreadCount(): Promise<number> {
  const r = await fetch("/api/admin/notifications/count");
  if (!r.ok) throw new Error(`notifications/count ${r.status}`);
  const d = await r.json();
  return typeof d?.unread === "number" ? d.unread : 0;
}

function Notifications() {
  const t = useT(SHELL_MESSAGES);
  const { formatDateTime } = useFormat();
  const qc = useQueryClient();
  // AA-878 — the read-only viewer reads the bell but never clears it (the BFF and the backend refuse the PUT).
  const canMarkRead = !isReadOnlyRole(useAdminIdentity().role);
  const [open, setOpen] = useState(false);
  const [notifs, setNotifs] = useState<Notif[]>([]);
  const ref = useRef<HTMLDivElement>(null);

  // Unread count: polled every 120 s, paused while the tab is hidden, refreshed on focus when
  // older than 60 s. A failed fetch keeps the last count (react-query keeps data on error), as the
  // old setInterval did; no retry so a down backend costs one call per tick, not two.
  const { data: unread = 0 } = useQuery({
    queryKey: NOTIF_COUNT_KEY,
    queryFn: fetchUnreadCount,
    refetchInterval: NOTIF_POLL_MS,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    staleTime: 60_000,
    retry: false,
  });

  // Click-outside closes the dropdown.
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open]);

  function toggle() {
    const next = !open;
    setOpen(next);
    if (next) {
      fetch("/api/admin/notifications?unread_only=false&limit=10")
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => d && setNotifs(d.items))
        .catch(() => {});
    }
  }

  function markAllRead() {
    fetch("/api/admin/notifications/read-all", { method: "PUT" })
      .then(() => {
        qc.setQueryData(NOTIF_COUNT_KEY, 0);
        setNotifs((n) => n.map((x) => ({ ...x, is_read: true })));
      })
      .catch(() => {});
  }

  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button
        onClick={toggle}
        title={t("notifications")}
        aria-label={t("notifications")}
        style={{
          position: "relative", display: "flex", alignItems: "center", justifyContent: "center",
          width: 36, height: 36, borderRadius: 8, border: "none",
          background: "transparent", cursor: "pointer", color: K.ink3,
        }}
      >
        <Bell size={17} />
        {unread > 0 && (
          <span style={{
            position: "absolute", top: 4, right: 4,
            background: K.danger, color: K.onDanger,
            borderRadius: 999, fontSize: 9, fontWeight: 700,
            minWidth: 14, height: 14, display: "grid", placeItems: "center", padding: "0 3px",
          }}>{unread > 99 ? "99+" : unread}</span>
        )}
      </button>
      {open && (
        <div style={{
          position: "absolute", top: "100%", right: 0, marginTop: 6, width: 320, zIndex: 100,
          background: K.card, border: `1px solid ${K.line}`, borderRadius: 10,
          boxShadow: "0 12px 32px rgba(0,0,0,0.18)", maxHeight: 360, overflowY: "auto",
        }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 14px", borderBottom: `1px solid ${K.line}` }}>
            <span style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.ink }}>{t("notifications")}</span>
            {unread > 0 && canMarkRead && (
              <button onClick={markAllRead} style={{ background: "none", border: "none", cursor: "pointer", fontSize: TYPE.caption, color: K.accentDeep, fontWeight: 600 }}>
                {t("markAllRead")}
              </button>
            )}
          </div>
          {notifs.length === 0 ? (
            <div style={{ padding: "18px 14px", fontSize: TYPE.caption, color: K.muted, textAlign: "center" }}>{t("noNotifications")}</div>
          ) : notifs.map((n) => (
            <div key={n.id} style={{ padding: "9px 14px", background: n.is_read ? "transparent" : alpha(K.accent, 8), borderBottom: `1px solid ${K.line2}` }}>
              <div style={{ fontSize: TYPE.caption, color: K.ink, fontWeight: n.is_read ? 400 : 600 }}>{n.title || n.event_type}</div>
              {n.message && <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"] }}>{n.message}</div>}
              <div style={{ fontSize: TYPE.caption, color: K.muted2, marginTop: SPACE["2xs"] }}>{formatDateTime(n.created_at)}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Account menu (avatar → Settings, Sign out) ──────────────────────────────
function AccountMenu() {
  const t = useT(SHELL_MESSAGES);
  const roleLabel = useT(RBAC_MESSAGES);
  const router = useRouter();
  const { userName, role, roleName } = useAdminIdentity();   // AA-1155: roleName = a custom role's name
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open]);

  // AA-816 (C4): a full navigation, not router.push. For a Cognito session the logout route answers
  // with the Cognito /logout URL, which must be visited to clear the managed-login cookie (otherwise
  // the next sign-in is silent for up to an hour); a legacy session gets "/login". Only those two
  // shapes are followed (logoutNavigationTarget); anything else goes to /login.
  async function logout() {
    let target = LOGIN_PATH;
    try {
      const res = await fetch("/api/auth/admin-logout", { method: "POST" });
      const data = (await res.json().catch(() => ({}))) as { redirect?: unknown };
      target = logoutNavigationTarget(data.redirect);
    } catch {
      // ignore — go to /login either way; middleware re-verifies on the next request.
    }
    window.location.assign(target);
  }

  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button
        onClick={() => setOpen((v) => !v)}
        aria-label={t("accountMenu")}
        style={{
          display: "flex", alignItems: "center", gap: SPACE.sm, padding: `${SPACE.xs} ${SPACE.sm} ${SPACE.xs} ${SPACE.xs}`,
          borderRadius: 999, border: `1px solid ${K.line}`, background: K.card, cursor: "pointer",
          fontFamily: sans,
        }}
      >
        <span style={{
          width: 28, height: 28, borderRadius: "50%", background: K.accent,
          display: "grid", placeItems: "center", color: "var(--aa-on-accent)", fontWeight: 700, fontSize: TYPE.caption,
        }}>{userName.charAt(0).toUpperCase()}</span>
        <span className="aa-topbar-account-name" style={{ fontSize: TYPE.small, fontWeight: 500, color: K.ink, maxWidth: 120, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {userName}
        </span>
        <ChevronDown size={14} style={{ color: K.muted2 }} />
      </button>
      {open && (
        <div style={{
          position: "absolute", top: "100%", right: 0, marginTop: 6, width: 200, zIndex: 100,
          background: K.card, border: `1px solid ${K.line}`, borderRadius: 10,
          boxShadow: "0 12px 32px rgba(0,0,0,0.18)", overflow: "hidden",
        }}>
          <div style={{ padding: "10px 14px", borderBottom: `1px solid ${K.line}` }}>
            <div style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink, fontFamily: serif }}>{userName}</div>
            <div style={{ fontSize: TYPE.caption, color: K.muted }}>{isStaffRole(role) ? roleLabel(role) : roleName}</div>
          </div>
          <MenuRow icon={<Settings size={15} />} label={t("settings")} onClick={() => { setOpen(false); router.push("/admin/settings"); }} />
          {/* AA-1366: the self-service Security page (password, authenticator app); outside the admin shell. */}
          <MenuRow icon={<ShieldCheck size={15} />} label={t("security")} onClick={() => { setOpen(false); window.location.assign("/security"); }} />
          <MenuRow icon={<LogOut size={15} />} label={t("signOut")} onClick={logout} />
        </div>
      )}
    </div>
  );
}

function MenuRow({ icon, label, onClick }: { icon: React.ReactNode; label: string; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      style={{
        display: "flex", alignItems: "center", gap: 10, width: "100%", padding: "9px 14px",
        border: "none", background: "transparent", cursor: "pointer", color: K.ink3,
        fontSize: TYPE.small, fontFamily: sans, textAlign: "left",
      }}
    >
      <span style={{ color: K.muted2, display: "flex" }}>{icon}</span>
      {label}
    </button>
  );
}
