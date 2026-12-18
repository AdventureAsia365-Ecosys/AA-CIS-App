// app/admin/platform/roles/RoleTabsSection.messages.ts — AA-1431: the tabs-per-role editor of Roles & permissions, in
// English and Vietnamese. Role names are lib/rbac.messages.ts; page names the nav labels (app/_kit/nav.messages.ts).

import { defineMessages } from "../../../_kit/core/i18n";

export const ROLE_TABS = defineMessages(
  {
    title: "Tabs each role sees",
    intro:
      "Each standard role sees only the menu tabs ticked here; a hidden tab leaves the menu and the search, and a link to it shows a not-allowed page. Administrators always see every tab. A greyed box is a page the role's permissions do not open.",
    readOnly: "Only an administrator on a company sign-in can change this list.",
    unavailable: "The database update that stores this list is not applied yet; the default list is in force.",
    colTab: "Tab",
    save: "Save tabs",
    saving: "Saving…",
    reset: "Back to the default",
    discard: "Discard changes",
    saved: "Saved. People see the new tabs within a few minutes, or at their next sign-in.",
    loadError: "Could not load the tabs per role",
    locked: "This role's permissions do not open this page",
    always: "Administrators always see every tab",
    shows: "Shown",
  },
  {
    title: "Mỗi vai trò thấy tab nào",
    intro:
      "Mỗi vai trò chuẩn chỉ thấy các tab menu được đánh dấu ở đây; tab bị ẩn biến khỏi menu và ô tìm kiếm, đường dẫn tới nó hiện trang không được phép. Quản trị viên luôn thấy mọi tab. Ô màu xám là trang mà quyền của vai trò không mở được.",
    readOnly: "Chỉ quản trị viên đăng nhập bằng tài khoản công ty mới đổi được danh sách này.",
    unavailable: "Bản cập nhật cơ sở dữ liệu lưu danh sách này chưa được áp dụng; danh sách mặc định đang có hiệu lực.",
    colTab: "Tab",
    save: "Lưu tab",
    saving: "Đang lưu…",
    reset: "Về mặc định",
    discard: "Bỏ thay đổi",
    saved: "Đã lưu. Mọi người thấy tab mới trong vài phút, hoặc ở lần đăng nhập tiếp theo.",
    loadError: "Không tải được danh sách tab theo vai trò",
    locked: "Quyền của vai trò này không mở được trang này",
    always: "Quản trị viên luôn thấy mọi tab",
    shows: "Hiện",
  },
);
