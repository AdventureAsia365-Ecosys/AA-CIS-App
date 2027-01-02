// app/admin/places/queue.messages.ts — AA-1314: the work queue of Content › Places in English and Vietnamese: the
// chips, and for each reason code of services/places/validity.py a readable label and what to do about it. An unknown
// code shows as it is (lib/placesQueue.test.mjs checks that every code of the API has both texts).

import { defineMessages } from "../../_kit/core/i18n";

export const PQ = defineMessages(
  {
    queue: "Places to fix",
    blocksMap: "Blocks the map",
    allFindings: "All findings",
    chip: (label: string, n: number) => `${label} (${n})`,
    searchFindings: "Search tours and places",
    noMatch: "No finding matches the search",
    noMatchDesc: "Try another word, or pick All findings to search the whole list.",
    nothingBlocks: "Nothing blocks the map",
    nothingBlocksDesc: "Every place of these tours can be shown on the map. Other findings are under All findings.",
    twoPoints: (pin: string, expected: string, km: number) =>
      `The pin is at ${pin}. The lookup expected the place at ${expected}, ${km} km away.`,
    theFindings: "the places to fix",
    theCoverage: "the coverage of the places",
  },
  {
    queue: "Địa điểm cần sửa",
    blocksMap: "Chặn bản đồ",
    allFindings: "Mọi phát hiện",
    chip: (label: string, n: number) => `${label} (${n})`,
    searchFindings: "Tìm tour và địa điểm",
    noMatch: "Không có dòng nào khớp",
    noMatchDesc: 'Thử từ khác, hoặc chọn "Mọi phát hiện" để tìm trong cả danh sách.',
    nothingBlocks: "Không có gì chặn bản đồ",
    nothingBlocksDesc: "Mọi địa điểm của các tour này hiện được trên bản đồ. Các phát hiện khác nằm ở Mọi phát hiện.",
    twoPoints: (pin: string, expected: string, km: number) =>
      `Điểm ghim ở ${pin}. Lượt tra cứu dự kiến địa điểm ở ${expected}, cách ${km} km.`,
    theFindings: "danh sách địa điểm cần sửa",
    theCoverage: "độ phủ của địa điểm",
  },
);

export const REASON_LABEL = defineMessages(
  {
    ranged_heading: "One heading for several days",
    missing_day_numbers: "Day numbers skip or repeat",
    duration_text_vs_days: "Fewer days than the duration",
    extra_days: "More days than the duration",
    same_destination_names: "One place, several spellings",
    near_duplicate: "Two pins for one place",
    possible_duplicate: "Maybe the same place",
    linear_feature: "Route shown as a pin",
    area_feature: "Area shown as a pin",
    linear_without_shape: "Route with no line yet",
    no_day_text: "Day has no text",
    day_text_not_naming: "Day text does not name the place",
    place_not_confirmed: "Place not found on the map",
    place_not_known: "Place not known",
    partial_route: "Town far from the known nights",
    far_from_hint: "Pin may be in the wrong place",
  },
  {
    ranged_heading: "Một tiêu đề cho nhiều ngày",
    missing_day_numbers: "Số ngày bị nhảy hoặc lặp",
    duration_text_vs_days: "Ít ngày hơn thời lượng",
    extra_days: "Nhiều ngày hơn thời lượng",
    same_destination_names: "Một địa điểm, nhiều cách viết",
    near_duplicate: "Hai điểm ghim cho một địa điểm",
    possible_duplicate: "Có thể là cùng địa điểm",
    linear_feature: "Tuyến đang hiện như điểm ghim",
    area_feature: "Khu vực đang hiện như điểm ghim",
    linear_without_shape: "Tuyến chưa có đường vẽ",
    no_day_text: "Ngày không có nội dung",
    day_text_not_naming: "Nội dung ngày không nhắc địa điểm",
    place_not_confirmed: "Chưa tìm thấy trên bản đồ",
    place_not_known: "Địa điểm chưa được nhận ra",
    partial_route: "Thị trấn xa các đêm đã biết",
    far_from_hint: "Điểm ghim có thể sai chỗ",
  },
);

/** One line per reason: what to do about it. */
export const REASON_TODO = defineMessages(
  {
    ranged_heading: "Nothing to fix: each day of the range uses this text.",
    missing_day_numbers: "Correct the day headings of the tour so they run from day 1 without a gap.",
    duration_text_vs_days: "Correct the duration of the tour, or write the missing days.",
    extra_days: "Correct the duration of the tour, or remove the extra days.",
    same_destination_names: "Nothing blocks the map: it is one pin. Use one spelling when you next edit the tour.",
    near_duplicate: "The duplicate merge joins the pins. An administrator can also preview the fix and apply it now.",
    possible_duplicate: "For information only: the duplicate check decides, nobody merges by hand.",
    linear_feature: "An administrator previews the fix and applies it: the place is then drawn as a line.",
    area_feature: "An administrator previews the fix and applies it: the place is then drawn as an area.",
    linear_without_shape: "Wait for the shape job. If it finds nothing, an administrator sets the line on the Lines tab.",
    no_day_text: "Write the text of this day in the tour.",
    day_text_not_naming: "Name the place in the text of this day, or correct the places of the day.",
    place_not_confirmed: "Check the spelling in the tour text. If it is right, leave it: the tour shows without this pin until a later lookup finds the place.",
    place_not_known: "Check the spelling, or name the town in the tour text. If both are right, leave it: a later lookup asks again.",
    partial_route: "Check that the point is the town this tour visits. If it is, leave it. If it is a town of the same name elsewhere, tell an administrator.",
    far_from_hint: "Two sources put this place far apart, and either can be right. If the pin is where the tour goes, leave it. If not, tell an administrator.",
  },
  {
    ranged_heading: "Không cần sửa: mỗi ngày trong khoảng đều dùng nội dung này.",
    missing_day_numbers: "Sửa tiêu đề các ngày của tour để chạy liên tục từ ngày 1.",
    duration_text_vs_days: "Sửa thời lượng của tour, hoặc viết các ngày còn thiếu.",
    extra_days: "Sửa thời lượng của tour, hoặc bỏ các ngày thừa.",
    same_destination_names: "Không chặn bản đồ: chỉ có một điểm ghim. Lần sửa tour tới hãy dùng một cách viết.",
    near_duplicate: "Lượt gộp trùng sẽ nhập các điểm ghim. Quản trị viên cũng có thể xem trước bản sửa và áp dụng ngay.",
    possible_duplicate: "Chỉ để biết: lượt kiểm tra trùng quyết định, không ai gộp tay.",
    linear_feature: "Quản trị viên xem trước bản sửa rồi áp dụng: địa điểm sẽ được vẽ thành đường.",
    area_feature: "Quản trị viên xem trước bản sửa rồi áp dụng: địa điểm sẽ được vẽ thành khu vực.",
    linear_without_shape: "Chờ job vẽ hình. Nếu job không tìm được, quản trị viên đặt đường ở tab Tuyến.",
    no_day_text: "Viết nội dung cho ngày này trong tour.",
    day_text_not_naming: "Nhắc tên địa điểm trong nội dung ngày này, hoặc sửa địa điểm của ngày.",
    place_not_confirmed: "Kiểm tra chính tả trong nội dung tour. Nếu đã đúng thì để nguyên: tour hiển thị không có điểm ghim này cho tới khi lượt tra sau tìm thấy.",
    place_not_known: "Kiểm tra chính tả, hoặc ghi rõ thị trấn trong nội dung tour. Nếu cả hai đã đúng thì để nguyên: lượt tra sau sẽ hỏi lại.",
    partial_route: "Kiểm tra điểm này có đúng là thị trấn tour ghé qua không. Nếu đúng thì để nguyên. Nếu là nơi trùng tên ở chỗ khác, hãy báo quản trị viên.",
    far_from_hint: "Hai nguồn đặt địa điểm này cách xa nhau, nguồn nào cũng có thể đúng. Nếu điểm ghim đúng nơi tour tới thì để nguyên. Nếu không, hãy báo quản trị viên.",
  },
);
