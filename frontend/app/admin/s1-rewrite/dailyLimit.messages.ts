// app/admin/s1-rewrite/dailyLimit.messages.ts — AA-1410 follow-up: the daily AI limit line of the S1 page (EN + VI).
import { defineMessages } from "../../_kit/core/i18n";

export const DL = defineMessages(
  {
    left: (tours: number, max: number, used: string, cap: string, at: string) =>
      `Today's AI limit: ${tours} of ${max} tours left, ${used} of ${cap} spent. It resets at ${at}.`,
    over: "These tours would go over today's AI limit, so the run would be refused.",
  },
  {
    left: (tours: number, max: number, used: string, cap: string, at: string) =>
      `Giới hạn AI hôm nay: còn ${tours}/${max} tour, đã dùng ${used}/${cap}. Đặt lại lúc ${at}.`,
    over: "Số tour này vượt giới hạn AI hôm nay nên lần chạy sẽ bị từ chối.",
  },
);
