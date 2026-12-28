// app/admin/_components/reviewPanel.messages.ts — AA-1303: the words of the one review panel (Compliance, Supply copy)
// in English and Vietnamese. The reasons, the evidence names and the decisions come from the page.

import { defineMessages } from "../../_kit/core/i18n";

export const RP = defineMessages(
  {
    why: "Why it is here",
    evidence: "Go to the evidence",
    bar: "Review actions",
    previous: "Previous",
    next: "Next",
    position: (n: number, total: number) => `${n} of ${total}`,
    waiting: (total: number) => `${total} in the list`,
    keys: "J next · K previous",
  },
  {
    why: "Vì sao mục này ở đây",
    evidence: "Tới phần bằng chứng",
    bar: "Thao tác duyệt",
    previous: "Trước",
    next: "Tiếp",
    position: (n: number, total: number) => `${n} trên ${total}`,
    waiting: (total: number) => `${total} mục trong danh sách`,
    keys: "J tới · K lùi",
  },
);
