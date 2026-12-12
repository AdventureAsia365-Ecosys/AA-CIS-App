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
    approveSelected: (n: number) => `Approve ${n} that would have published`,
    approveTitle: "Approve the ticked rows that would have published, one by one, with the same checks as Approve",
    noneEligible: "None of the ticked rows would have published",
    approved: (n: number) => `${n} approved`,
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
    approveSelected: (n: number) => `Duyệt ${n} dòng lẽ ra đã đăng`,
    approveTitle: "Duyệt từng dòng đã đánh dấu mà lẽ ra đã đăng, với cùng các bước kiểm như nút Duyệt",
    noneEligible: "Không dòng nào đã đánh dấu lẽ ra đã đăng",
    approved: (n: number) => `Đã duyệt ${n}`,
    refused: (n: number) => `${n} dòng chưa duyệt được: mở từng dòng để xem lý do`,
    failed: "Duyệt hàng loạt không thành công",
  },
);
