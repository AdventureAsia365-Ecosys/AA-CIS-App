// app/admin/upload/ImportHistory.messages.ts — AA-1494: the words of the report and the undo of one import (EN + VI). `why_*`: one per
// reason of importHistory.ts KEPT_REASONS.
import { defineMessages } from "../../_kit/core/i18n";

export const IH = defineMessages(
  {
    colPerson: "Imported by", colActions: "Actions", tabs: (names: string) => `Tabs: ${names}`,
    report: "Report", reportFor: (name: string) => `Download the report of ${name}`,
    reportFailed: "Could not download the report. Try again.",
    undo: "Undo", undoFor: (name: string) => `Undo the import of ${name}`,
    undone: (n: number) => `Undone: ${n} ${n === 1 ? "tour" : "tours"} removed`,
    title: "Undo this import", loading: "Counting the tours…", failed: "Could not read this import.",
    willRemove: (n: number) => (n === 1 ? "1 new tour will be removed." : `${n} new tours will be removed.`),
    nothing: "No tour of this import can be removed.",
    willDrop: (n: number) => (n === 1 ? "1 row that waits in Duplicate Review will be taken out."
      : `${n} rows that wait in Duplicate Review will be taken out.`),
    after: "The file can be imported again afterwards. A removed tour can still be restored one at a time.",
    keptTitle: (n: number) => (n === 1 ? "1 tour stays" : `${n} tours stay`),
    keptNote: "Delete these one by one if they should go too.",
    colTour: "Tour", colRow: "Tab and row", colReason: "Why it stays", oldVersion: "Open the old version",
    replacedNote: "Undo does not bring back a tour that this import replaced. Open the old version to make it live again.",
    confirm: (n: number) => (n === 1 ? "Remove 1 tour" : `Remove ${n} tours`), confirmRows: "Take the rows out",
    cancel: "Cancel", done: (n: number) => (n === 1 ? "Import undone: 1 tour removed." : `Import undone: ${n} tours removed.`),
    why_replaced: "It replaced a tour, or was added to one", why_superseded: "A later import replaced it", why_deleted: "Already deleted",
    why_published: "Published at least once", why_rewritten: "Rewritten, or a rewrite is running", why_edited: "Edited by a person",
    why_waiting: "A row in Duplicate Review waits against it",
  },
  {
    colPerson: "Người nhập", colActions: "Thao tác", tabs: (names: string) => `Tab: ${names}`,
    report: "Báo cáo", reportFor: (name: string) => `Tải báo cáo của ${name}`,
    reportFailed: "Không tải được báo cáo. Hãy thử lại.",
    undo: "Hoàn tác", undoFor: (name: string) => `Hoàn tác lần nhập ${name}`,
    undone: (n: number) => `Đã hoàn tác: gỡ ${n} tour`,
    title: "Hoàn tác lần nhập này", loading: "Đang đếm tour…", failed: "Không đọc được lần nhập này.",
    willRemove: (n: number) => `${n} tour mới sẽ được gỡ.`,
    nothing: "Không có tour nào của lần nhập này gỡ được.",
    willDrop: (n: number) => `${n} dòng đang chờ trong Duyệt trùng sẽ được bỏ ra.`,
    after: "Sau đó có thể nhập lại tệp này. Tour đã gỡ vẫn khôi phục được từng tour một.",
    keptTitle: (n: number) => `${n} tour được giữ lại`,
    keptNote: "Nếu cũng muốn bỏ các tour này, hãy xoá từng tour.",
    colTour: "Tour", colRow: "Tab và dòng", colReason: "Lý do giữ lại", oldVersion: "Mở bản cũ",
    replacedNote: "Hoàn tác không đưa lại tour mà lần nhập này đã thay. Mở bản cũ để cho bán lại.",
    confirm: (n: number) => `Gỡ ${n} tour`, confirmRows: "Bỏ các dòng ra",
    cancel: "Huỷ", done: (n: number) => `Đã hoàn tác: gỡ ${n} tour.`,
    why_replaced: "Đã thay hoặc thêm vào một tour có sẵn", why_superseded: "Lần nhập sau đã thay tour này", why_deleted: "Đã xoá từ trước",
    why_published: "Đã từng xuất bản", why_rewritten: "Đã viết lại, hoặc đang viết lại", why_edited: "Đã có người sửa",
    why_waiting: "Có dòng trong Duyệt trùng đang chờ so với tour này",
  },
);
