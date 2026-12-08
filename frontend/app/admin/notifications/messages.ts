// app/admin/notifications/messages.ts — AA-1254: the bell's "View all" page (every notification the person's role may
// read, with the page that handles each), English and Vietnamese.

import { defineMessages } from "../../_kit/core/i18n";

export const NOTIFICATIONS = defineMessages(
  {
    title: "Notifications",
    description: "Everything the bell has told you, newest first. Each row opens the page that handles it.",
    unreadOnly: "Unread only",
    showAll: "Show all",
    markAllRead: "Mark all read",
    markRead: "Mark read",
    open: "Open",
    openFor: (title: string) => `Open: ${title}`,
    none: "No notifications yet.",
    noUnread: "Nothing unread.",
    loadError: "Could not load the notifications.",
    newer: "Newer",
    older: "Older",
    pageN: (n: number) => `Page ${n}`,
  },
  {
    title: "Thông báo",
    description: "Mọi thông báo chuông đã gửi cho bạn, mới nhất trước. Mỗi dòng mở trang xử lý việc đó.",
    unreadOnly: "Chỉ chưa đọc",
    showAll: "Hiện tất cả",
    markAllRead: "Đánh dấu đã đọc hết",
    markRead: "Đánh dấu đã đọc",
    open: "Mở",
    openFor: (title: string) => `Mở: ${title}`,
    none: "Chưa có thông báo nào.",
    noUnread: "Không có thông báo chưa đọc.",
    loadError: "Không tải được thông báo.",
    newer: "Mới hơn",
    older: "Cũ hơn",
    pageN: (n: number) => `Trang ${n}`,
  },
);
