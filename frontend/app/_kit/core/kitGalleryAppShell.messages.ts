// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/kitGalleryAppShell.messages.ts
// The demo text of the gallery entries "app-shell" and "bottom-bar" (core/KitGalleryAppShell.tsx), English and
// Vietnamese. Invented labels only.

import { defineMessages } from "./i18n";

export const GALLERY_APP_SHELL_MESSAGES = defineMessages(
  {
    title: "App shell",
    bottomTitle: "Bottom bar (phone)",
    name: "Demo app",
    detail: "Kit gallery",
    brand: "Demo app Kit gallery, go to the start page",
    home: "Home",
    work: "Work",
    requests: "Requests",
    cases: "Cases",
    alerts: "Alerts",
    tours: "Tours",
    settings: "Settings",
    billing: "Plan and billing",
    website: "Website",
    signOut: "Sign out",
    terms: "Terms of use",
    role: "Reviewer",
    searchLabel: "Search tours, requests…",
    waiting: (n: string) => `${n} waiting`,
    body: "The sidebar, the top bar and the bottom bar of an app come from one config. Open the account menu at the top right.",
  },
  {
    title: "Khung ứng dụng",
    bottomTitle: "Thanh dưới (điện thoại)",
    name: "Ứng dụng mẫu",
    detail: "Bộ giao diện",
    brand: "Ứng dụng mẫu Bộ giao diện, về trang bắt đầu",
    home: "Trang chủ",
    work: "Công việc",
    requests: "Yêu cầu",
    cases: "Hồ sơ",
    alerts: "Cảnh báo",
    tours: "Tour",
    settings: "Cài đặt",
    billing: "Gói và thanh toán",
    website: "Trang web",
    signOut: "Đăng xuất",
    terms: "Điều khoản sử dụng",
    role: "Người duyệt",
    searchLabel: "Tìm tour, yêu cầu…",
    waiting: (n: string) => `${n} đang chờ`,
    body: "Thanh bên, thanh trên và thanh dưới của một ứng dụng dựng từ một cấu hình. Mở menu tài khoản ở góc trên bên phải.",
  },
);
