// app/admin/upload/WorkbookTabs.messages.ts — AA-1415: the tabs of an uploaded workbook in the Upload preview (which
// tab is read as tours, which columns are not imported) in English and Vietnamese. Tab names, column names and tour
// names stay as written in the file.

import { defineMessages } from "../../_kit/core/i18n";

export const WT = defineMessages(
  {
    title: "Tabs in this file",
    intro:
      "Every tab of the file is read. Tour tabs (one row per tour, or one block of rows per tour) are imported; supplier, price, overlap and reference tabs are listed but never become tours. Tick the tabs to import, then preview again.",
    colImport: "Import",
    colTab: "Tab",
    colKind: "Kind",
    colHeader: "Header row",
    colTours: "Tours",
    colNotImported: "Columns not imported",
    colNoItinerary: "Without itinerary",
    none: "—",
    kind_template: "Tour list",
    kind_block: "Tour blocks",
    kind_copy: "Copy of another tab",
    kind_prices: "Prices",
    kind_suppliers: "Suppliers",
    kind_duplicates: "Overlaps / removals",
    kind_reference: "Reference",
    noHeader: "no header found",
    applyTabs: "Preview with these tabs",
    applying: "Reading the file again…",
    droppedTitle: (n: number) => `Columns that will not be imported (${n})`,
    droppedIntro:
      "These columns have no field in CIS. Their cells are kept with each tour as source data, so nothing is lost, but they are not shown as tour fields.",
    noItineraryTitle: (n: number) => `Tours without an itinerary (${n})`,
    noItineraryIntro:
      "These tours have no day-by-day itinerary, so they cannot be rewritten and are skipped on Commit (day trips included).",
    rowN: (n: number) => `row ${n}`,
    selectAtLeastOne: "Tick at least one tour tab.",
  },
  {
    title: "Các tab trong tệp này",
    intro:
      "Mọi tab của tệp đều được đọc. Tab tour (mỗi dòng một tour, hoặc mỗi khối dòng một tour) được nhập; tab nhà cung cấp, bảng giá, danh sách trùng và tab tham khảo chỉ được liệt kê, không bao giờ thành tour. Đánh dấu các tab cần nhập rồi xem trước lại.",
    colImport: "Nhập",
    colTab: "Tab",
    colKind: "Loại",
    colHeader: "Dòng tiêu đề",
    colTours: "Tour",
    colNotImported: "Cột không nhập",
    colNoItinerary: "Không có lịch trình",
    none: "—",
    kind_template: "Danh sách tour",
    kind_block: "Khối tour",
    kind_copy: "Bản chép tab khác",
    kind_prices: "Bảng giá",
    kind_suppliers: "Nhà cung cấp",
    kind_duplicates: "Trùng / cần xoá",
    kind_reference: "Tham khảo",
    noHeader: "không tìm thấy tiêu đề",
    applyTabs: "Xem trước với các tab này",
    applying: "Đang đọc lại tệp…",
    droppedTitle: (n: number) => `Các cột sẽ không được nhập (${n})`,
    droppedIntro:
      "Các cột này không có trường tương ứng trong CIS. Ô của chúng được giữ cùng mỗi tour làm dữ liệu nguồn nên không mất gì, nhưng không hiện thành trường của tour.",
    noItineraryTitle: (n: number) => `Tour không có lịch trình (${n})`,
    noItineraryIntro:
      "Các tour này không có lịch trình theo ngày nên không viết lại được và bị bỏ qua khi lưu (gồm cả tour trong ngày).",
    rowN: (n: number) => `dòng ${n}`,
    selectAtLeastOne: "Hãy đánh dấu ít nhất một tab tour.",
  },
);
