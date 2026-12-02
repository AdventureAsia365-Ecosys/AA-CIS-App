// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/currency.messages.ts
// AA-1219 — the text of the kit currency controls (CurrencySelect, CurrencyNotEnabled), English and Vietnamese.

import { defineMessages } from "./i18n";

export const CURRENCY_MESSAGES = defineMessages(
  {
    notEnabledOption: (code: string) => `${code} (not enabled)`,
    notOfferedOption: (code: string) => `${code} (not offered here)`,
    notEnabled: "Not enabled",
    notEnabledTitle: (code: string) =>
      `${code} is not an enabled currency. The stored value is kept as it is; an administrator can enable ${code} in CIS Platform › Settings › Enabled currencies.`,
    noneOffered: "No currency can be chosen here",
  },
  {
    notEnabledOption: (code: string) => `${code} (chưa bật)`,
    notOfferedOption: (code: string) => `${code} (không dùng ở đây)`,
    notEnabled: "Chưa bật",
    notEnabledTitle: (code: string) =>
      `${code} chưa được bật. Giá trị đã lưu được giữ nguyên; quản trị viên có thể bật ${code} ở CIS Platform › Settings › Enabled currencies.`,
    noneOffered: "Không có tiền tệ nào để chọn ở đây",
  },
);
