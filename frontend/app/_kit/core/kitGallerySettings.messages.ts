// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/kitGallerySettings.messages.ts
// AA-1238 — the demo text of the gallery's settings page entry (core/KitGalleryForms.tsx), English and Vietnamese.
// Invented names only.

import { defineMessages } from "./i18n";

export const GALLERY_SETTINGS_MESSAGES = defineMessages(
  {
    entry: "Settings page (form hook, one Save)",
    agencyTitle: "Agency",
    agencyHelp: "Shown on every quote.",
    name: "Name",
    nameValue: "Riverside Travel",
    nameError: "Enter the agency's name.",
    code: "Short code",
    codeHint: "Try TAKEN to see a refusal from the server at its field.",
    codeError: "Enter a short code.",
    codeTaken: "Another agency uses this code.",
    refused: "Could not save this section.",
    saved: "Saved.",
    mailTitle: "Notices",
    weekly: "Send a weekly summary",
    sendTest: "Send a test",
  },
  {
    entry: "Trang cài đặt (form hook, một nút Lưu)",
    agencyTitle: "Đại lý",
    agencyHelp: "Hiện trên mọi báo giá.",
    name: "Tên",
    nameValue: "Riverside Travel",
    nameError: "Hãy nhập tên đại lý.",
    code: "Mã ngắn",
    codeHint: "Nhập TAKEN để xem máy chủ từ chối ngay tại ô.",
    codeError: "Hãy nhập mã ngắn.",
    codeTaken: "Đại lý khác đang dùng mã này.",
    refused: "Chưa lưu được phần này.",
    saved: "Đã lưu.",
    mailTitle: "Thông báo",
    weekly: "Gửi bản tóm tắt hằng tuần",
    sendTest: "Gửi thử",
  },
);
