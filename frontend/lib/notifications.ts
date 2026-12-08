// frontend/lib/notifications.ts
// AA-1254 (root ADR 0025 decision 4.6) — the staff bell's rows (GET /api/admin/notifications, scoped by role on the
// backend): each row carries a readable `title` and the page that handles it (`href`, from the backend registry
// api/services/notification_labels.py). The bell dropdown (app/_kit/NotificationsBell.tsx) and the "View all" page
// (/admin/notifications) share these helpers. Pure, tested in lib/openItems.test.mjs.

export interface Notif {
  id: number;
  event_type: string;
  title: string;
  message: string;
  entity_type: string;
  entity_id: string;
  is_read: boolean;
  created_at: string;
  /** The page that handles it (AA-1254); null when none. */
  href?: string | null;
}

export const NOTIFICATIONS_PAGE = "/admin/notifications";
/** Rows the bell dropdown shows; the rest are on the View all page. */
export const BELL_ROWS = 10;

export function notificationsApi(opts: { limit: number; offset?: number; unreadOnly?: boolean }): string {
  const q = new URLSearchParams({
    unread_only: opts.unreadOnly ? "true" : "false", limit: String(opts.limit), offset: String(opts.offset ?? 0),
  });
  return `/api/admin/notifications?${q.toString()}`;
}

/** A row's link: its page when it is a same-app admin path the person may open, else null (no dead link). */
export function notifLink(n: Pick<Notif, "href">, canOpen: (path: string) => boolean): string | null {
  const href = n.href;
  if (!href || !href.startsWith("/admin/") || href.startsWith("//")) return null;
  const path = href.split(/[?#]/)[0];
  return canOpen(path) ? href : null;
}

/** The text of a row: the readable title, never the raw event key (an old row without one gets its words). */
export function notifTitle(n: Pick<Notif, "title" | "event_type">): string {
  const title = (n.title || "").trim();
  if (title && title !== n.event_type) return title;
  const words = n.event_type.replace(/[._]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Notification";
}
