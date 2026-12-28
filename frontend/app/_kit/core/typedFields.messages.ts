// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/typedFields.messages.ts
// AA-1243 — the text of the kit's typed fields (NumberFields.tsx, MonthDayField.tsx, SearchField.tsx), English and
// Vietnamese. Month names come from the browser (Intl.DateTimeFormat), not from here.

import { defineMessages } from "./i18n";

export const TYPED_FIELD_MESSAGES = defineMessages(
  {
    increase: "Increase",
    decrease: "Decrease",
    notNumber: "Not a number. Use a point for decimals.",
    belowMin: (min: string) => `The lowest value is ${min}.`,
    aboveMax: (max: string) => `The highest value is ${max}.`,
    tooManyDecimals: (n: number) => (n === 0 ? "Whole numbers only." : `At most ${n} decimal ${n === 1 ? "place" : "places"}.`),
    month: "Month",
    day: "Day",
    notADay: (value: string) => `${value} (not a day)`,
    choosePart: "Choose both the month and the day.",
    clearSearch: "Clear search",
  },
  {
    increase: "Tăng",
    decrease: "Giảm",
    notNumber: "Không phải số. Dùng dấu chấm cho phần thập phân.",
    belowMin: (min: string) => `Giá trị thấp nhất là ${min}.`,
    aboveMax: (max: string) => `Giá trị cao nhất là ${max}.`,
    tooManyDecimals: (n: number) => (n === 0 ? "Chỉ nhận số nguyên." : `Tối đa ${n} chữ số thập phân.`),
    month: "Tháng",
    day: "Ngày",
    notADay: (value: string) => `${value} (không phải một ngày)`,
    choosePart: "Chọn cả tháng và ngày.",
    clearSearch: "Xoá tìm kiếm",
  },
);
