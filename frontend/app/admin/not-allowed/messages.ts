// app/admin/not-allowed/messages.ts — AA-1431: the page a tab outside the person's role sends to, English and
// Vietnamese.

import { defineMessages } from "../../_kit/core/i18n";

export const NOT_ALLOWED = defineMessages(
  {
    header: "Page not available",
    title: "This page is not part of your role",
    description: "Your menu does not include this page. An administrator can change which pages you see.",
    back: "Go to your start page",
  },
  {
    header: "Không mở được trang",
    title: "Trang này không thuộc vai trò của bạn",
    description: "Menu của bạn không có trang này. Quản trị viên có thể đổi những trang bạn được thấy.",
    back: "Về trang bắt đầu của bạn",
  },
);
