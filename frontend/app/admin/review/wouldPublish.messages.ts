// app/admin/review/wouldPublish.messages.ts — AA-1410 follow-up: the "would have published" badge, filter and batch
// approve of the Review Queue (EN + VI).
import { defineMessages } from "../../_kit/core/i18n";

export const WP = defineMessages(
  {
    badge: "Would have published",
    badgeTitle: "A held S1 run that passed every check: automatic publishing (shadow) would have put it live. "
      + "An approver still decides.",
    filterAria: "Would have published",
    filterAll: "All rows",
    filterOn: (n: number) => `Would have published (${n})`,
    approveSelected: (n: number) => `Approve ${n}`,
    approveTitle: (n: number) => `Approve the ${n} ticked rows that would have published, one by one, with the same `
      + "checks as Approve",
    approved: (n: number) => `${n} approved`,
    notLive: (n: number) => `${n} approved, but publishing to Master did not finish. Check the live versions in Master Content.`,
    refused: (n: number) => `${n} not approved: open each one to see why`,
    failed: "The batch approve failed",
  },
  {
    badge: "Lẽ ra đã đăng",
    badgeTitle: "Lần chạy S1 bị giữ đã qua mọi bước kiểm: đăng tự động (chạy bóng) lẽ ra đã đưa lên. "
      + "Người duyệt vẫn quyết định.",
    filterAria: "Lẽ ra đã đăng",
    filterAll: "Mọi dòng",
    filterOn: (n: number) => `Lẽ ra đã đăng (${n})`,
    approveSelected: (n: number) => `Duyệt ${n}`,
    approveTitle: (n: number) => `Duyệt từng dòng trong ${n} dòng đã đánh dấu mà lẽ ra đã đăng, với cùng các bước kiểm `
      + "như nút Duyệt",
    approved: (n: number) => `Đã duyệt ${n}`,
    notLive: (n: number) => `Đã duyệt ${n} nhưng bước đưa lên Master chưa hoàn tất. Hãy kiểm tra bản đang chạy ở Master Content.`,
    refused: (n: number) => `${n} dòng chưa duyệt được: mở từng dòng để xem lý do`,
    failed: "Duyệt hàng loạt không thành công",
  },
);
