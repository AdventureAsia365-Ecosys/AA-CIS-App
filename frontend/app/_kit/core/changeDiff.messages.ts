// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/changeDiff.messages.ts
// AA-1226 — the text of the kit ChangeDiff (core/ChangeDiff.tsx), English and Vietnamese. Kept apart from
// kit.messages.ts so a ChangeDiff change does not touch the shared kit catalogue.

import { defineMessages } from "./i18n";

export const CHANGE_DIFF_MESSAGES = defineMessages(
  {
    changes: "Changes",
    field: "Field",
    before: "Before",
    after: "After",
    yes: "Yes",
    no: "No",
    linkedRecord: "Linked record",
    noChanges: "No field changed",
    unchanged: (n: number) => (n === 1 ? "1 field did not change" : `${n} fields did not change`),
  },
  {
    changes: "Thay đổi",
    field: "Trường",
    before: "Trước",
    after: "Sau",
    yes: "Có",
    no: "Không",
    linkedRecord: "Bản ghi liên kết",
    noChanges: "Không trường nào thay đổi",
    unchanged: (n: number) => `${n} trường không đổi`,
  },
);
