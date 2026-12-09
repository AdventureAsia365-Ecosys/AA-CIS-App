// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/country.messages.ts
// AA-1242 — the text of the kit CountrySelect (core/CountrySelect.tsx), English and Vietnamese. Country names come from
// the browser (Intl.DisplayNames), not from here.

import { defineMessages } from "./i18n";

export const COUNTRY_MESSAGES = defineMessages(
  {
    choose: "Choose a country",
    notOfferedOption: (name: string) => `${name} (not offered here)`,
    unknownOption: (value: string) => `${value} (not a country code)`,
    noneOffered: "No country can be chosen here",
  },
  {
    choose: "Chọn quốc gia",
    notOfferedOption: (name: string) => `${name} (không dùng ở đây)`,
    unknownOption: (value: string) => `${value} (không phải mã quốc gia)`,
    noneOffered: "Không có quốc gia nào để chọn ở đây",
  },
);
