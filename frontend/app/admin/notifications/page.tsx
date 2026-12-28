"use client";
// app/admin/notifications/page.tsx — AA-1254 (root ADR 0025 decision 4.6): the bell's "View all". Every notification
// the person's role may read (the backend scopes them, GET /admin/notifications), newest first, 50 a page (server
// side: limit + offset), with the readable sentence, its details, the time and a link to the page that handles it
// (lib/notifications.ts notifLink: only a page the person may open). "Unread only" filters on the server; "Mark all
// read" and "Mark read" are refused to the read-only viewer (AA-878) and hidden for it.
// S309 UAT D1: the filter lives in the address (?unread=1), so Today's "Unread alerts" row opens the unread list.

import { Suspense, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Button, EmptyState, ErrorState, K, PageFrame, PageHeader, Section, apiGet, sans, useAdminIdentity, useFormat, useT,
  SPACE, TYPE, alpha,
} from "../../_kit";
import { NOTIF_COUNT_KEY } from "../../_kit/NotificationsBell";
import { useRoleTabs } from "../../_kit/useRoleTabs";
import { notifLink, notifTitle, notificationsApi, type Notif } from "@/lib/notifications";
import { canSeePage, isReadOnlyRole } from "@/lib/rbac";
import { NOTIFICATIONS } from "./messages";

const PAGE_SIZE = 50;

export default function NotificationsPage() {
  // useSearchParams (the unread filter): a Suspense boundary for `next build`.
  return (
    <Suspense>
      <NotificationsList />
    </Suspense>
  );
}

/** The unread filter of the address (?unread=1) and the toggle that writes it. */
function useUnreadFilter(onChange: () => void) {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const unreadOnly = params.get("unread") === "1";
  const toggle = () => {
    onChange();
    router.replace(unreadOnly ? pathname : `${pathname}?unread=1`, { scroll: false });
  };
  return { unreadOnly, toggle };
}

function NotificationsList() {
  const t = useT(NOTIFICATIONS);
  const qc = useQueryClient();
  const { role } = useAdminIdentity();
  const tabs = useRoleTabs();   // a page outside the menu gets no link (AA-1110)
  const canMark = !isReadOnlyRole(role);
  const [page, setPage] = useState(0);
  const { unreadOnly, toggle } = useUnreadFilter(() => setPage(0));
  const key = ["admin-notifications-page", page, unreadOnly] as const;
  const q = useQuery({
    queryKey: key,
    queryFn: () => apiGet<{ items: Notif[] }>(notificationsApi({ limit: PAGE_SIZE, offset: page * PAGE_SIZE, unreadOnly })),
    retry: false,
  });
  const reload = () => {
    void qc.invalidateQueries({ queryKey: ["admin-notifications-page"] });
    void qc.invalidateQueries({ queryKey: NOTIF_COUNT_KEY });
  };
  const mark = (path: string) => { fetch(path, { method: "PUT" }).then(reload).catch(() => {}); };
  const items = q.data?.items ?? [];

  return (
    <PageFrame>
      <PageHeader title={t("title")} description={t("description")} actions={
        <HeaderActions unreadOnly={unreadOnly} canMark={canMark}
          onToggle={toggle}
          onMarkAll={() => mark("/api/admin/notifications/read-all")} />
      } />
      <Section testId="notifications-list">
        {q.isError && <ErrorState message={(q.error as Error)?.message || t("loadError")} onRetry={reload} />}
        {q.data && items.length === 0 && <EmptyState title={unreadOnly ? t("noUnread") : t("none")} />}
        {items.map((n) => (
          <Row key={n.id} n={n} href={notifLink(n, (p) => canSeePage(role, p, tabs))}
            onRead={canMark && !n.is_read ? () => mark(`/api/admin/notifications/${n.id}/read`) : undefined} />
        ))}
        <Pager page={page} hasOlder={items.length >= PAGE_SIZE} setPage={setPage} />
      </Section>
    </PageFrame>
  );
}

/** "Unread only" / "Show all" and, for a role that may clear the bell, "Mark all read". */
function HeaderActions({ unreadOnly, canMark, onToggle, onMarkAll }: {
  unreadOnly: boolean; canMark: boolean; onToggle: () => void; onMarkAll: () => void;
}) {
  const t = useT(NOTIFICATIONS);
  return (
    <span style={{ display: "inline-flex", gap: SPACE.md, flexWrap: "wrap" }}>
      <Button variant="secondary" size="sm" onClick={onToggle} aria-pressed={unreadOnly}>
        {unreadOnly ? t("showAll") : t("unreadOnly")}
      </Button>
      {canMark && <Button variant="secondary" size="sm" onClick={onMarkAll}>{t("markAllRead")}</Button>}
    </span>
  );
}

/** Newer / page N / Older (server paging: limit + offset). */
function Pager({ page, hasOlder, setPage }: {
  page: number; hasOlder: boolean; setPage: (f: (p: number) => number) => void;
}) {
  const t = useT(NOTIFICATIONS);
  return (
    <div style={pager}>
      <Button variant="ghost" size="sm" disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
        {t("newer")}
      </Button>
      <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("pageN", page + 1)}</span>
      <Button variant="ghost" size="sm" disabled={!hasOlder} onClick={() => setPage((p) => p + 1)}>
        {t("older")}
      </Button>
    </div>
  );
}

function Row({ n, href, onRead }: { n: Notif; href: string | null; onRead?: () => void }) {
  const t = useT(NOTIFICATIONS);
  const { formatDateTime } = useFormat();
  const title = notifTitle(n);
  return (
    <div data-testid="notification-row" data-read={n.is_read ? "1" : "0"}
      style={{ ...rowStyle, background: n.is_read ? "transparent" : alpha(K.accent, 6) }}>
      <div style={{ minWidth: 0, flex: 1 }}>
        <div style={{ fontSize: TYPE.small, color: K.ink, fontWeight: n.is_read ? 400 : 600 }}>{title}</div>
        {n.message && <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"] }}>{n.message}</div>}
        <div style={{ fontSize: TYPE.caption, color: K.muted2, marginTop: SPACE["2xs"] }}>{formatDateTime(n.created_at)}</div>
      </div>
      <span style={{ display: "inline-flex", gap: SPACE.sm, alignItems: "center", flexShrink: 0 }}>
        {onRead && <Button variant="ghost" size="sm" onClick={onRead}>{t("markRead")}</Button>}
        {href && (
          <Link href={href} aria-label={t("openFor", title)} style={openLink}>{t("open")}</Link>
        )}
      </span>
    </div>
  );
}

const rowStyle: React.CSSProperties = {
  display: "flex", gap: SPACE.md, alignItems: "center", padding: `${SPACE.sm} ${SPACE.md}`,
  borderBottom: `1px solid ${K.line2}`, fontFamily: sans, minWidth: 0,
};
const pager: React.CSSProperties = {
  display: "flex", gap: SPACE.md, alignItems: "center", justifyContent: "flex-end", marginTop: SPACE.md,
};
const openLink: React.CSSProperties = { fontSize: TYPE.small, fontWeight: 600, color: K.accentDeep, fontFamily: sans };
