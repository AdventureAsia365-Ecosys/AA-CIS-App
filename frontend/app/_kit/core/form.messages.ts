// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/form.messages.ts
// AA-1238 — the text of the kit form hook and the settings frame (core/useKitForm.ts, core/useLeaveGuard.tsx,
// core/SettingsPage.tsx), English and Vietnamese. A page's own field errors stay in the page's catalogue.

import { defineMessages } from "./i18n";

export const FORM_MESSAGES = defineMessages(
  {
    save: "Save",
    saving: "Saving…",
    discard: "Discard",
    saveBar: "Unsaved changes on this page",
    unsaved: "You have unsaved changes",
    notSaved: "Not everything was saved. Check the message in the section.",
    failed: "Could not save. What you typed is still here. Try again.",
    leaveTitle: "Leave without saving?",
    leaveBody: "This page has changes you have not saved. They are lost when you leave.",
    leave: "Leave without saving",
    stay: "Stay on this page",
  },
  {
    save: "Lưu",
    saving: "Đang lưu…",
    discard: "Bỏ thay đổi",
    saveBar: "Thay đổi chưa lưu trên trang này",
    unsaved: "Bạn có thay đổi chưa lưu",
    notSaved: "Chưa lưu được tất cả. Hãy xem thông báo trong từng phần.",
    failed: "Chưa lưu được. Nội dung bạn nhập vẫn còn. Hãy thử lại.",
    leaveTitle: "Rời trang mà không lưu?",
    leaveBody: "Trang này có thay đổi bạn chưa lưu. Thay đổi sẽ mất khi bạn rời trang.",
    leave: "Rời trang, không lưu",
    stay: "Ở lại trang này",
  },
);
