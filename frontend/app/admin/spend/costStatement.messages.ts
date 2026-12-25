// app/admin/spend/costStatement.messages.ts — AA-1197 slice 3: AI & spend › Spend › Statement (the whole system's
// monthly cost, CostStatement.tsx) in English and Vietnamese. Row names, basis labels, reasons, source errors and the
// rule come from the API in English (the CSV and the PDF carry the same words); the page's own words are here.

import { defineMessages } from "../../_kit/core/i18n";

export const STATEMENT = defineMessages(
  {
    intro:
      "What the whole system cost in one month: each AWS account's stored bill, the providers the system pays outside AWS as its own call records price them, and the fixed monthly plans listed in Platform › Settings. Nothing is counted twice.",
    month: "Month",
    monthAria: "Statement month",
    provisional: (month: string) => `${month} is provisional`,
    provisionalBody: "At least one AWS bill of this month is missing or still an estimate, or the month is not over, so these "
      + "figures can change.",
    openClosed: (month: string) => `Open ${month}, the last month with final bills`,
    downloadCsv: "Download CSV",
    downloadPdf: "Download PDF",
    downloading: "Downloading…",
    downloadFailed: (msg: string) => `Download failed: ${msg}`,
    loadError: "Could not load the cost statement.",
    empty: "Nothing recorded for this month",
    emptyHint: "No AWS bill is stored and no paid call was recorded for this month.",
    colItem: "Item",
    colBasis: "Basis",
    colUsage: "Usage",
    colAmount: "Amount",
    calls: (n: number) => (n === 1 ? "1 call" : `${n.toLocaleString("en-US")} calls`),
    totals: "Totals",
    grandTotal: "Grand total",
    missingTitle: "AWS accounts without a stored bill (not in the totals)",
    missingNoBill: "no bill stored for this month",
    missingNotConfigured: "no Cost Explorer reader yet",
    leftOutTitle: "Left out (already counted elsewhere or free)",
    notIncludedTitle: "Not on this statement",
    statusEstimated: "Estimated",
    statusFinal: "Final",
    statusClosed: "Closed",
    generated: (when: string) => `Computed ${when}`,
  },
  {
    intro:
      "Toàn hệ thống tốn bao nhiêu trong một tháng: hoá đơn đã lưu của từng tài khoản AWS, các nhà cung cấp hệ thống trả tiền ngoài AWS theo giá mà chính sổ ghi lượt gọi của hệ thống tính, và các gói cố định hằng tháng ghi trong Platform › Settings. Không khoản nào bị tính hai lần.",
    month: "Tháng",
    monthAria: "Tháng của bảng kê",
    provisional: (month: string) => `Số liệu ${month} còn tạm tính`,
    provisionalBody: "Ít nhất một hoá đơn AWS của tháng này còn thiếu hoặc còn là ước tính, hoặc tháng chưa hết, nên các số này còn có "
      + "thể đổi.",
    openClosed: (month: string) => `Mở ${month}, tháng gần nhất đã chốt hoá đơn`,
    downloadCsv: "Tải CSV",
    downloadPdf: "Tải PDF",
    downloading: "Đang tải…",
    downloadFailed: (msg: string) => `Tải không được: ${msg}`,
    loadError: "Không tải được bảng kê chi phí.",
    empty: "Tháng này chưa ghi nhận gì",
    emptyHint: "Chưa lưu hoá đơn AWS nào và chưa ghi lượt gọi trả phí nào trong tháng này.",
    colItem: "Khoản",
    colBasis: "Căn cứ",
    colUsage: "Sử dụng",
    colAmount: "Số tiền",
    calls: (n: number) => `${n.toLocaleString("en-US")} lượt gọi`,
    totals: "Tổng cộng",
    grandTotal: "Tổng cộng tất cả",
    missingTitle: "Tài khoản AWS chưa có hoá đơn lưu (không tính vào tổng)",
    missingNoBill: "chưa lưu hoá đơn tháng này",
    missingNotConfigured: "chưa có quyền đọc Cost Explorer",
    leftOutTitle: "Không cộng (đã tính ở chỗ khác hoặc miễn phí)",
    notIncludedTitle: "Không có trong bảng kê này",
    statusEstimated: "Ước tính",
    statusFinal: "Đã chốt",
    statusClosed: "Đã đóng",
    generated: (when: string) => `Tính lúc ${when}`,
  },
);
