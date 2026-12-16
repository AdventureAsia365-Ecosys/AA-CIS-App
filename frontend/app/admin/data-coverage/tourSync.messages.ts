// app/admin/data-coverage/tourSync.messages.ts — AA-1428: the section Tour sync in English and Vietnamese. The sentence
// and the repair of each check come from the API in both languages.

import { defineMessages } from "../../_kit/core/i18n";

export const TOUR_SYNC = defineMessages(
  {
    title: "Tour sync",
    description: "Does everything made from the live tours match the text they show? Facts, scores, places, photos, "
      + "public pages and agency copies. The check only reads; a rerun wave closes only after it passed.",
    runNow: "Check now",
    running: "Checking…",
    runTitle: "Compare every live tour with everything made from it. Nothing is changed.",
    queued: "The check is in the queue. This section shows the result when it is done.",
    alreadyRunning: "A check is already running.",
    loadError: "Could not load the tour sync check",
    runError: "The check could not be started",
    passed: "In step",
    failed: (n: number) => `${n} ${n === 1 ? "check" : "checks"} found a difference`,
    notReady: "Not proven",
    never: "Not checked yet",
    notReadyWhy: (jobs: number) => jobs > 0
      ? `${jobs} tour ${jobs === 1 ? "job was" : "jobs were"} still running, so this check proves nothing. It runs again by itself when they are done.`
      : "At least one check could not run. Press Check now to try again.",
    neverWhy: "The first check runs tonight, or now when you press Check now.",
    checkedAt: "Checked",
    colWhat: "What the check looks for",
    colCount: "Count",
    colWhere: "Where",
    colRepair: "How to put it right",
    older: (n: number) => `+ ${n} on tours with an older text`,
    more: (n: number) => `and ${n} more`,
    kindWrong: "Found",
    kindUnproven: "Did not run",
    kindList: "For your information",
    kindFine: "None found",
    allFine: "Nothing differs.",
    showAll: (n: number) => `Show all ${n} checks`,
    showOpen: "Show only what differs",
    overrides: "Waves closed without a passing check",
    overrideLine: (name: string, reason: string) => `${name}: ${reason}`,
  },
  {
    title: "Đồng bộ tour",
    description: "Mọi thứ được tạo ra từ các tour đang bán có khớp với nội dung tour đang hiển thị không? Gồm dữ kiện, "
      + "điểm, địa danh, ảnh, trang công khai và bản của đại lý. Phép kiểm chỉ đọc; một đợt chạy lại chỉ được đóng sau "
      + "khi phép kiểm đạt.",
    runNow: "Kiểm ngay",
    running: "Đang kiểm…",
    runTitle: "So mọi tour đang bán với mọi thứ được tạo ra từ nó. Không thay đổi gì.",
    queued: "Phép kiểm đang trong hàng đợi. Mục này sẽ hiện kết quả khi xong.",
    alreadyRunning: "Đang có một phép kiểm chạy rồi.",
    loadError: "Không tải được phép kiểm đồng bộ tour",
    runError: "Không bắt đầu được phép kiểm",
    passed: "Khớp",
    failed: (n: number) => `${n} phép kiểm thấy sai lệch`,
    notReady: "Chưa chứng minh được",
    never: "Chưa kiểm lần nào",
    notReadyWhy: (jobs: number) => jobs > 0
      ? `Còn ${jobs} job tour đang chạy nên lần kiểm này chưa chứng minh được gì. Hệ thống tự kiểm lại khi chúng xong.`
      : "Có ít nhất một phép kiểm không chạy được. Bấm Kiểm ngay để thử lại.",
    neverWhy: "Lần kiểm đầu tiên chạy đêm nay, hoặc ngay bây giờ nếu bạn bấm Kiểm ngay.",
    checkedAt: "Đã kiểm",
    colWhat: "Phép kiểm tìm điều gì",
    colCount: "Số lượng",
    colWhere: "Ở đâu",
    colRepair: "Cách sửa",
    older: (n: number) => `+ ${n} ở tour có nội dung cũ hơn`,
    more: (n: number) => `và ${n} mục khác`,
    kindWrong: "Có, cần sửa",
    kindUnproven: "Chưa chạy được",
    kindList: "Để biết",
    kindFine: "Không thấy",
    allFine: "Không có gì sai lệch.",
    showAll: (n: number) => `Xem cả ${n} phép kiểm`,
    showOpen: "Chỉ xem phần sai lệch",
    overrides: "Đợt chạy được đóng khi phép kiểm chưa đạt",
    overrideLine: (name: string, reason: string) => `${name}: ${reason}`,
  },
);
