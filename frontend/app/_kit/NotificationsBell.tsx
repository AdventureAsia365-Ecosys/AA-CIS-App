"use client";
// app/_kit/NotificationsBell.tsx — the staff bell of the topbar (moved out of Topbar.tsx by AA-1254). The unread count
// is polled every 120 s (paused while the tab is hidden); opening the bell reads the newest rows. AA-1254 (root ADR
// 0025 decision 4.6): each row shows the backend's readable sentence (api/services/notification_labels.py, never the
// raw event key) and links to the page that handles it when the person may open that page; "View all" opens
// /admin/notifications and "Open Today" the Today page, where the same unread count is one Keep an eye on row (one
// number, journey T1). AA-878: the read-only viewer reads the bell but never clears it.

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import { K, alpha, SPACE, TYPE } from "./core/tokens";
import { useFormat, useT } from "./core/useI18n";
import { canSeePage, isReadOnlyRole } from "@/lib/rbac";
import { BELL_ROWS, NOTIFICATIONS_PAGE, notifLink, notifTitle, notificationsApi, type Notif } from "@/lib/notifications";
import { useAdminIdentity } from "./useAdminIdentity";
import { useRoleTabs } from "./useRoleTabs";
import { SHELL_MESSAGES } from "./shell.messages";

export const NOTIF_COUNT_KEY = ["admin-notifications-count"] as const;
const NOTIF_POLL_MS = 120_000;
const TODAY_PAGE = "/admin/today";

async function fetchUnreadCount(): Promise<number> {
  const r = await fetch("/api/admin/notifications/count");
  if (!r.ok) throw new Error(`notifications/count ${r.status}`);
  const d = await r.json();
  return typeof d?.unread === "number" ? d.unread : 0;
}

/** Click outside the bell closes the dropdown. */
function useClickOutside(open: boolean, ref: React.RefObject<HTMLDivElement | null>, close: () => void) {
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) close();
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [open, ref, close]);
}

export function NotificationsBell() {
  const t = useT(SHELL_MESSAGES);
  const qc = useQueryClient();
  const { role } = useAdminIdentity();
  const tabs = useRoleTabs();   // a page outside the menu gets no link (AA-1110)
  const canMarkRead = !isReadOnlyRole(role);
  const [open, setOpen] = useState(false);
  const [notifs, setNotifs] = useState<Notif[]>([]);
  const ref = useRef<HTMLDivElement>(null);
  useClickOutside(open, ref, () => setOpen(false));

  // A failed fetch keeps the last count (react-query keeps data on error); no retry so a down backend costs one call
  // per tick, not two.
  const { data: unread = 0 } = useQuery({
    queryKey: NOTIF_COUNT_KEY,
    queryFn: fetchUnreadCount,
    refetchInterval: NOTIF_POLL_MS,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    staleTime: 60_000,
    retry: false,
  });
  const unreadText = unread > 99 ? "99+" : String(unread);

  function toggle() {
    const next = !open;
    setOpen(next);
    if (next) {
      fetch(notificationsApi({ limit: BELL_ROWS }))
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
      {/* The name holds the visible unread count (WCAG 2.5.3 label in name): "Notifications, 5 unread". */}
      <button onClick={toggle} title={t("notifications")}
        aria-label={unread > 0 ? t("notificationsUnread", unreadText) : t("notifications")} aria-expanded={open}
        data-testid="bell-toggle" style={bellButton}>
        <Bell size={17} />
        {unread > 0 && <span style={badge} data-testid="bell-unread">{unreadText}</span>}
      </button>
      {open && (
        <div style={panel} data-testid="bell-panel">
          <div style={panelHead}>
            <span style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.ink }}>{t("notifications")}</span>
            {unread > 0 && canMarkRead && (
              <button onClick={markAllRead} style={textButton}>{t("markAllRead")}</button>
            )}
          </div>
          {notifs.length === 0
            ? <div style={emptyRow}>{t("noNotifications")}</div>
            : notifs.map((n) => (
              <BellRow key={n.id} n={n} href={notifLink(n, (p) => canSeePage(role, p, tabs))} onOpen={() => setOpen(false)} />
            ))}
          <div style={panelFoot}>
            <Link href={NOTIFICATIONS_PAGE} onClick={() => setOpen(false)} data-testid="bell-view-all" style={linkText}>
              {t("viewAllNotifications")}
            </Link>
            {canSeePage(role, TODAY_PAGE, tabs) && (
              <Link href={TODAY_PAGE} onClick={() => setOpen(false)} data-testid="bell-open-today" style={linkText}>
                {t("openToday")}
              </Link>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function BellRow({ n, href, onOpen }: { n: Notif; href: string | null; onOpen: () => void }) {
  const t = useT(SHELL_MESSAGES);
  const { formatDateTime } = useFormat();
  const title = notifTitle(n);
  const body = (
    <>
      <div style={{ fontSize: TYPE.caption, color: K.ink, fontWeight: n.is_read ? 400 : 600 }}>{title}</div>
      {n.message && <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"] }}>{n.message}</div>}
      <div style={{ fontSize: TYPE.caption, color: K.muted2, marginTop: SPACE["2xs"] }}>{formatDateTime(n.created_at)}</div>
    </>
  );
  const style = { ...row, background: n.is_read ? "transparent" : alpha(K.accent, 8) };
  if (!href) return <div style={style} data-testid="bell-row">{body}</div>;
  return (
    <Link href={href} onClick={onOpen} aria-label={t("openNotification", title)} data-testid="bell-row"
      style={{ ...style, display: "block", textDecoration: "none" }}>
      {body}
    </Link>
  );
}

const bellButton: React.CSSProperties = {
  position: "relative", display: "flex", alignItems: "center", justifyContent: "center",
  width: 36, height: 36, borderRadius: 8, border: "none", background: "transparent", cursor: "pointer", color: K.ink3,
};
const badge: React.CSSProperties = {
  position: "absolute", top: 4, right: 4, background: K.danger, color: K.onDanger, borderRadius: 999, fontSize: 9,
  fontWeight: 700, minWidth: 14, height: 14, display: "grid", placeItems: "center", padding: "0 3px",
};
const panel: React.CSSProperties = {
  position: "absolute", top: "100%", right: 0, marginTop: 6, width: 320, zIndex: 100, background: K.card,
  border: `1px solid ${K.line}`, borderRadius: 10, boxShadow: "0 12px 32px rgba(0,0,0,0.18)", maxHeight: 400,
  overflowY: "auto",
};
const panelHead: React.CSSProperties = {
  display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 14px",
  borderBottom: `1px solid ${K.line}`,
};
const panelFoot: React.CSSProperties = {
  padding: `${SPACE.sm} ${SPACE.md}`, display: "flex", justifyContent: "center", gap: SPACE.lg, flexWrap: "wrap",
};
const textButton: React.CSSProperties = {
  background: "none", border: "none", cursor: "pointer", fontSize: TYPE.caption, color: K.accentDeep, fontWeight: 600,
};
const linkText: React.CSSProperties = { fontSize: TYPE.caption, color: K.accentDeep, fontWeight: 600 };
const emptyRow: React.CSSProperties = { padding: "18px 14px", fontSize: TYPE.caption, color: K.muted, textAlign: "center" };
const row: React.CSSProperties = { padding: "9px 14px", borderBottom: `1px solid ${K.line2}` };
