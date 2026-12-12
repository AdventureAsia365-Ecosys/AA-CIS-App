// app/admin/platform/delivery/nonCodeRed.messages.ts — AA-1273: the non-code red rate card of Platform › Delivery in
// English and Vietnamese. App and workflow names come from GitHub and stay as they are.

import { defineMessages } from "../../../_kit/core/i18n";

export const NON_CODE_RED = defineMessages(
  {
    title: "Deploys red without a code cause",
    description: (days: string, target: string) =>
      `Share of each app's deploy runs on the default branch over the last ${days} days that went red for a reason outside the change. Target: under ${target}. This card keeps its own window; the time range above does not change it.`,
    tip: "A red deploy run counts as non-code when a re-run of the same commit passed, a later deploy of the same commit passed, or every red job failed in a known infrastructure step (runner lost, checkout, cloud or registry login). Every other red run counts as a code failure.",
    targetUnset: "the target setting",
    colApp: "App",
    colRate: "Non-code red rate",
    colState: "Against target",
    colRuns: "Deploy runs",
    colRed: "Red",
    colNonCode: "Non-code red",
    colCauses: "Why non-code",
    colUnread: "Not read yet",
    within: "Within target",
    over: "Over target",
    few: "Too few runs",
    none: "No data",
    causes: (rerun: string, later: string, infra: string) =>
      `${rerun} re-run green · ${later} later run green · ${infra} infra step`,
    unreadTip: "The Not read yet column counts runs whose jobs the collector has not read yet: they are left out of the rate, never guessed.",
    empty: "The published summary has no non-code red rate yet. It appears after the next run of the root Delivery metrics workflow.",
    overCount: (n: number) => (n === 1 ? "1 app over target" : `${n} apps over target`),
    allWithin: "Every app with enough runs is within target",
    thresholds: "Change the target",
  },
  {
    title: "Lượt deploy đỏ không do code",
    description: (days: string, target: string) =>
      `Tỷ lệ lượt chạy deploy trên nhánh mặc định của mỗi app trong ${days} ngày qua bị đỏ vì lý do ngoài thay đổi. Mục tiêu: dưới ${target}. Thẻ này có khung thời gian riêng; khoảng thời gian chọn ở trên không đổi nó.`,
    tip: "Một lượt deploy đỏ được tính là không do code khi chạy lại cùng commit thì qua, một lượt deploy sau của cùng commit thì qua, hoặc mọi job đỏ đều hỏng ở một bước hạ tầng đã biết (mất runner, checkout, đăng nhập cloud hoặc registry). Mọi lượt đỏ khác được tính là lỗi do code.",
    targetUnset: "mức trong phần cài đặt",
    colApp: "App",
    colRate: "Tỷ lệ đỏ không do code",
    colState: "So với mục tiêu",
    colRuns: "Lượt deploy",
    colRed: "Đỏ",
    colNonCode: "Đỏ không do code",
    colCauses: "Vì sao không do code",
    colUnread: "Chưa đọc",
    within: "Đạt mục tiêu",
    over: "Vượt mục tiêu",
    few: "Quá ít lượt chạy",
    none: "Chưa có số liệu",
    causes: (rerun: string, later: string, infra: string) =>
      `${rerun} chạy lại thì qua · ${later} lượt sau thì qua · ${infra} bước hạ tầng`,
    unreadTip: "Cột Chưa đọc đếm các lượt mà bộ thu thập chưa đọc job: chúng không được tính vào tỷ lệ, không bao giờ đoán.",
    empty: "Bản tóm tắt đã đăng chưa có tỷ lệ đỏ không do code. Số liệu xuất hiện sau lượt chạy kế tiếp của workflow Delivery metrics ở repo gốc.",
    overCount: (n: number) => `${n} app vượt mục tiêu`,
    allWithin: "Mọi app có đủ lượt chạy đều đạt mục tiêu",
    thresholds: "Đổi mục tiêu",
  },
);
