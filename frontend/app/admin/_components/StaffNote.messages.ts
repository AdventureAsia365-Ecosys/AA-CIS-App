// app/admin/_components/StaffNote.messages.ts — AA-1488: the staff note of a waiting row, English and Vietnamese.

import { defineMessages } from "../../_kit/core/i18n";

export const NOTE = defineMessages(
  {
    title: "What to check",
    add: "Add a note",
    edit: "Edit note",
    placeholder: "What is unclear, and where to look",
    save: "Save note",
    cancel: "Cancel",
    failed: "The note was not saved. It may be too long (2,000 characters at most), or the row is closed already: copy your text, reload the page and try again.",
  },
  {
    title: "Cần kiểm tra",
    add: "Thêm ghi chú",
    edit: "Sửa ghi chú",
    placeholder: "Điều gì chưa rõ, xem ở đâu",
    save: "Lưu ghi chú",
    cancel: "Hủy",
    failed: "Chưa lưu được ghi chú. Ghi chú có thể quá dài (tối đa 2.000 ký tự) hoặc dòng này đã đóng: chép lại nội dung, tải lại trang rồi thử lại.",
  },
);
