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
    keyGoesTo: (key: string, control: string) => `${key} goes to ${control}`,
    // The list of shortcuts (`?`)
    group: "Review",
    nextRecord: "Next record",
    previousRecord: "Previous record",
    nextFinding: "Next finding",
    previousFinding: "Previous finding",
    goTo: (control: string) => `Move to “${control}”, without pressing it`,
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
    keyGoesTo: (key: string, control: string) => `${key} tới nút ${control}`,
    group: "Duyệt",
    nextRecord: "Mục tiếp theo",
    previousRecord: "Mục trước",
    nextFinding: "Chỗ tiếp theo",
    previousFinding: "Chỗ trước",
    goTo: (control: string) => `Tới nút “${control}”, không bấm nút`,
  },
);
