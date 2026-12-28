// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/kitGalleryFields.messages.ts
// Demo text of the gallery's number, percentage, day-of-year and search fields (KitGalleryForms.tsx NumberFieldsDemo),
// English and Vietnamese. Invented examples only.

import { defineMessages } from "./i18n";

export const GALLERY_FIELDS_MESSAGES = defineMessages(
  {
    entry: "Number, percentage, day of the year and search fields",
    normal: "Normal",
    invalid: "Not accepted",
    disabled: "Disabled",
    days: "Free cancellation",
    daysHint: "0 to 90 days before the trip starts.",
    daysUnit: "days",
    percent: "Deposit",
    percentHint: "The percentage as typed, two decimals at most.",
    monthDay: "High season starts",
    monthDayHint: "The same day every year.",
    search: "Find a boat",
    searchPlaceholder: "Name of the boat",
    searchValue: "River Lantern",
    searchShort: "Ri",
    searchError: "Type at least 3 letters.",
  },
  {
    entry: "Ô số, phần trăm, ngày trong năm và tìm kiếm",
    normal: "Bình thường",
    invalid: "Không được nhận",
    disabled: "Bị khoá",
    days: "Huỷ miễn phí",
    daysHint: "Từ 0 đến 90 ngày trước khi chuyến đi bắt đầu.",
    daysUnit: "ngày",
    percent: "Đặt cọc",
    percentHint: "Số phần trăm như đã gõ, tối đa hai chữ số thập phân.",
    monthDay: "Mùa cao điểm bắt đầu",
    monthDayHint: "Cùng một ngày mỗi năm.",
    search: "Tìm thuyền",
    searchPlaceholder: "Tên thuyền",
    searchValue: "Đèn Lồng Sông",
    searchShort: "Đè",
    searchError: "Gõ ít nhất 3 chữ cái.",
  },
);
