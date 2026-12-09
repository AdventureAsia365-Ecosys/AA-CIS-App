// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/chart.messages.ts
// AA-1232 — the text of the kit chart parts (core/Sparkline.tsx), English and Vietnamese.

import { defineMessages } from "./i18n";

export const CHART_MESSAGES = defineMessages(
  {
    trend: (n: number, first: string, last: string) => `Trend over ${n} points, from ${first} to ${last}`,
  },
  {
    trend: (n: number, first: string, last: string) => `Xu hướng qua ${n} điểm, từ ${first} đến ${last}`,
  },
);
