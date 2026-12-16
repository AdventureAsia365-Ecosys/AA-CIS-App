// app/admin/today/messages.ts — AA-1156 / AA-1190 My work, AA-1254 Today (the landing page: what waits for the
// signed-in person, in bands Late, Due today, Decide, Do, Keep an eye on), English and Vietnamese. The tile keys match
// lib/myWork.ts MY_WORK_TILES (and the backend's TILES).

import { defineMessages } from "../../_kit/core/i18n";

export const MY_WORK = defineMessages(
  {
    title: "Today",
    description: "What is waiting for you, the most urgent first. Each row opens its page with the same filter, so the "
      + "number there matches the number here.",
    deployHold: "Deploys: hold",
    deployClear: "Deploys: clear (CIS)",
    deployUnknown: "Deploys: not checked",
    deployHoldTitle: (reasons: string) => `Do not merge or deploy backend now: ${reasons}. CIS only: Booking and `
      + "Partner job tables are not read here.",
    deployClearTitle: "CIS only: no CIS job is queued or running and no rerun wave is open. Booking and Partner job "
      + "tables are not read here: their own deploy check still applies.",
    deployUnknownTitle: "The deploy gate could not be read. Check Jobs before a deploy.",
    alertsUnread: "Unread alerts",
    tourSync: "Tour data out of step with the tours (Tour sync)",
    tourSyncUnproven: "Tour data not checked for too long (Tour sync)",
    platformNeedsYou: "Platform: needs you",
    platformSource: "Platform status",
    engineeringHidden: "Engineering rows are hidden on your Today page.",
    nextWatch: (label: string, n: number) => `${label}: ${n} waiting`,
    bandApprove: "Needs your approval",
    bandApproveDesc: "Changes another person made that you may approve. Your own proposals are left out while a second "
      + "person must approve them.",
    bandWork: "Content work",
    bandWorkDesc: "The content queues your role works.",
    bandPlatform: "Platform",
    bandPlatformDesc: "Problems the status page sees open now. Open Overview to handle them.",
    bandWatch: "Keep an eye on",
    bandWatchDesc: "Backlog and items that wait for a policy decision. Not counted in the total above.",
    emptyQueues: (n: number) => `Nothing waiting in ${n} queue${n === 1 ? "" : "s"}`,
    settings_to_approve: "Settings to approve",
    settings_to_approve_info: "Open proposals on Platform › Settings that you may approve. The link opens the app tab of "
      + "the oldest proposal with only the settings that have one.",
    compliance_exceptions_to_approve: "Compliance exceptions to approve",
    compliance_exceptions_to_approve_info: "Proposed exceptions (accepted risks) on Compliance readiness › Exceptions "
      + "that you may approve.",
    erasure_to_approve: "Data erasure to approve",
    erasure_to_approve_info: "Tenant offboarding requests whose DRY RUN plan waits for an administrator's approval.",
    ops_open_problems: "Platform problems open",
    ops_open_problems_info: "Alarms firing, services below their desired count and failed rollouts that the status "
      + "sampler sees open now. Overview shows each one.",
    // AA-1406
    content_to_publish: "Sent for your approval",
    content_to_publish_info: "Tour wording a writer sent for approval and open fact drafts, oldest first. Your own "
      + "drafts and wording you approve from its Review Queue row are left out. Each item opens its draft.",
    sent_for_approval: "Sent for approval: yours",
    sent_for_approval_info: "What you sent for approval and your open fact drafts. An administrator or a content lead "
      + "publishes them; saving the wording again takes it back until you send it again. Not counted in the total.",
    review_held_by_policy: "Held by policy",
    review_held_by_policy_info: "Review Queue rows held by the elephant-riding policy: the content writer rewords "
      + "them; not counted in the total (filter: Elephant riding policy).",
    // AA-1404: the writer's rewording line
    policyReword: (n: number) => `Tours to reword (animal interaction): ${n}`,
    policyRewordLate: (n: number) => ` · ${n} late`,
    policyRewordTitle: "Tours that offer riding an elephant: reword the highlighted words, then the tour follows the "
      + "normal approve and publish.",
    // AA-1409: the tech lead's count line (administrators only, never the business owner)
    closedAutomatically: (n: number) => `Closed automatically yesterday: ${n}`,
    closedAutomaticallyTitle: "Older versions in the Review Queue that the daily pass closed yesterday because a newer "
      + "version of the tour is live. Nothing was published; an administrator can reopen one.",
    refresh: "Refresh",
    refreshing: "Refreshing…",
    contentBand: "Content",
    contentBandDesc: "The queues your role works. A tile shows how many items wait and how long the oldest has waited.",
    bookingLink: "Booking: My work",
    roleGuideLink: "Your job here",
    roleGuideLinkTitle: "Open the role guide at your role: what you do, where to start and what only you approve",
    bookingLinkTitle: "Open the Booking staff dashboard (same sign-in)",
    loadError: "Could not load your work.",
    nothing: "Nothing for your role here yet.",
    nothingDesc: "Today shows the queues and approvals your role may act on. Use the menu to open the pages your role "
      + "reads.",
    allClear: "Nothing is waiting.",
    totalWaiting: (n: number) => `${n} item${n === 1 ? "" : "s"} waiting in all.`,
    oldest: (age: string) => `Oldest: ${age}`,
    noneWaiting: "Nothing waiting",
    unavailable: "Not available yet",
    open: "Open",
    updated: (at: string) => `Updated ${at}`,
    review_assigned_to_me: "Review Queue: assigned to you",
    review_assigned_to_me_info: "Held tours you were asked to read and decide (sell or send back to fix), with their "
      + "due dates. Not added to the total: the same rows are in the Review Queue tiles below (filter: Assigned to me).",
    review_waiting: "Review Queue: ready to review",
    review_waiting_info: "Rewrites the quality gate held for a person, without the rows held by a policy (filter: "
      + "pending, Without a policy hold).",
    supply_drafts: "Supply copy: drafts to review",
    supply_drafts_info: "Hotels and services with a written draft that waits for review, first drafts and redrafts "
      + "of published or stale content alike (filter: Draft waiting for review).",
    supply_no_description: "Hotels and services with no description",
    supply_no_description_info: "Booking shows no CIS text for these and no draft was ever written (status: No content "
      + "yet). Stale items wait for their automatic redraft and are not counted here.",
    aa_content_drafts: "AA content: drafts",
    aa_content_drafts_info: "AA content items with a draft waiting to be published (status: Draft).",
    place_cards_to_review: "Place cards to review",
    place_cards_to_review_info: "Cards the models drafted and checked that no person has verified yet (status: "
      + "auto_checked). Backlog: not counted in the total.",
    compliance_holds: "Compliance holds",
    compliance_holds_info: "Open flags of agency content: no Adventure Asia subject, or a post about a retired tour.",
    tours_without_cover: "Live tours without a cover photo",
    tours_without_cover_info: "Live tours with no cover travellers can see (a matched photo with its rendition, or "
      + "the cover picked for a hand-made tour): they see a destination photo or a plain tile instead. Backlog: not "
      + "counted in the total. Photos › Overview counts the same tours.",
    // AA-1410: held S1 runs the shadow auto-publish switch would have published
    s1_decided_for_you: "Decided for you: would have published",
    s1_decided_for_you_info: "S1 runs of the content writer that passed every check, held for your approval. "
      + "Automatic publishing is off: open the list, tick the rows and approve them together. Not counted in the total.",
    coverShare: (have: number, total: number) => `${have} of ${total} live tours have a cover`,
  },
  {
    title: "Hôm nay",
    description: "Những việc đang chờ bạn, việc gấp nhất trước. Mỗi dòng mở đúng trang với cùng bộ lọc, nên con số ở "
      + "đó khớp với con số ở đây.",
    deployHold: "Deploy: tạm dừng",
    deployClear: "Deploy: được (CIS)",
    deployUnknown: "Deploy: chưa kiểm được",
    deployHoldTitle: (reasons: string) => `Chưa merge hay deploy backend lúc này: ${reasons}. Chỉ CIS: bảng job `
      + "của Booking và Partner không được đọc ở đây.",
    deployClearTitle: "Chỉ CIS: không có job CIS nào đang chờ hay đang chạy và không có wave chạy lại nào đang mở. "
      + "Bảng job của Booking và Partner không được đọc ở đây: kiểm tra deploy riêng của chúng vẫn áp dụng.",
    deployUnknownTitle: "Không đọc được cổng deploy. Xem trang Jobs trước khi deploy.",
    alertsUnread: "Cảnh báo chưa đọc",
    tourSync: "Dữ liệu tour chưa khớp với nội dung tour (Đồng bộ tour)",
    tourSyncUnproven: "Dữ liệu tour đã lâu chưa được kiểm (Đồng bộ tour)",
    platformNeedsYou: "Nền tảng: cần bạn xem",
    platformSource: "Trạng thái nền tảng",
    engineeringHidden: "Các dòng kỹ thuật được ẩn trên trang Hôm nay của bạn.",
    nextWatch: (label: string, n: number) => `${label}: ${n} đang chờ`,
    bandApprove: "Cần bạn duyệt",
    bandApproveDesc: "Thay đổi do người khác lập mà bạn được duyệt. Đề xuất của chính bạn không tính khi cần người thứ "
      + "hai duyệt.",
    bandWork: "Việc nội dung",
    bandWorkDesc: "Các hàng đợi nội dung vai trò của bạn xử lý.",
    bandPlatform: "Nền tảng",
    bandPlatformDesc: "Sự cố trang trạng thái đang thấy mở. Mở Tổng quan để xử lý.",
    bandWatch: "Theo dõi",
    bandWatchDesc: "Tồn đọng và mục chờ quyết định chính sách. Không tính vào tổng ở trên.",
    emptyQueues: (n: number) => `Không có gì đang chờ ở ${n} hàng đợi`,
    settings_to_approve: "Cài đặt chờ duyệt",
    settings_to_approve_info: "Đề xuất đang mở ở Platform › Settings mà bạn được duyệt. Liên kết mở tab ứng dụng của đề "
      + "xuất cũ nhất, chỉ hiện các cài đặt có đề xuất.",
    compliance_exceptions_to_approve: "Ngoại lệ tuân thủ chờ duyệt",
    compliance_exceptions_to_approve_info: "Ngoại lệ (rủi ro chấp nhận) đang đề xuất ở Compliance readiness › "
      + "Exceptions mà bạn được duyệt.",
    erasure_to_approve: "Xoá dữ liệu chờ duyệt",
    erasure_to_approve_info: "Yêu cầu offboarding tenant có kế hoạch DRY RUN đang chờ quản trị viên duyệt.",
    ops_open_problems: "Sự cố nền tảng đang mở",
    ops_open_problems_info: "Cảnh báo đang kêu, dịch vụ thiếu task và lần rollout lỗi mà bộ lấy mẫu trạng thái đang thấy "
      + "mở. Tổng quan hiện từng mục.",
    content_to_publish: "Chờ bạn duyệt",
    content_to_publish_info: "Nội dung tour người viết đã gửi duyệt và bản nháp dữ kiện đang mở, cũ nhất trước. Không "
      + "gồm bản nháp của chính bạn và nội dung bạn duyệt từ dòng Review Queue của nó. Mỗi mục mở đúng bản nháp.",
    sent_for_approval: "Đã gửi duyệt: của bạn",
    sent_for_approval_info: "Những gì bạn đã gửi duyệt và bản nháp dữ kiện đang mở của bạn. Quản trị viên hoặc trưởng "
      + "nhóm nội dung xuất bản; lưu lại phần chữ sẽ rút lại cho tới khi bạn gửi lại. Không tính vào tổng.",
    review_held_by_policy: "Bị giữ theo chính sách",
    review_held_by_policy_info: "Dòng Review Queue bị giữ theo chính sách cưỡi voi: người viết nội dung viết lại; "
      + "không tính vào tổng (bộ lọc: Elephant riding policy).",
    policyReword: (n: number) => `Tour cần viết lại (tương tác động vật): ${n}`,
    policyRewordLate: (n: number) => ` · ${n} trễ hạn`,
    policyRewordTitle: "Các tour có cưỡi voi: viết lại các từ được đánh dấu, sau đó tour đi theo bước duyệt và xuất bản "
      + "bình thường.",
    closedAutomatically: (n: number) => `Tự động đóng hôm qua: ${n}`,
    closedAutomaticallyTitle: "Các phiên bản cũ trong Review Queue mà lượt chạy hằng ngày đã đóng hôm qua vì một phiên "
      + "bản mới hơn của tour đang bán. Không có gì được xuất bản; quản trị viên có thể mở lại.",
    refresh: "Làm mới",
    refreshing: "Đang làm mới…",
    contentBand: "Nội dung",
    contentBandDesc: "Các hàng đợi vai trò của bạn xử lý. Mỗi ô cho biết số mục đang chờ và mục cũ nhất đã chờ bao lâu.",
    bookingLink: "Booking: Việc của tôi",
    roleGuideLink: "Việc của bạn ở đây",
    roleGuideLinkTitle: "Mở hướng dẫn vai trò tại vai trò của bạn: bạn làm gì, bắt đầu từ đâu và việc gì chỉ bạn duyệt",
    bookingLinkTitle: "Mở bảng điều khiển nhân viên Booking (cùng một lần đăng nhập)",
    loadError: "Không tải được danh sách việc.",
    nothing: "Chưa có gì cho vai trò của bạn ở đây.",
    nothingDesc: "Today hiện hàng đợi và việc duyệt vai trò của bạn được làm. Dùng menu để mở các trang vai trò "
      + "của bạn được xem.",
    allClear: "Không có việc nào đang chờ.",
    totalWaiting: (n: number) => `Tổng cộng ${n} mục đang chờ.`,
    oldest: (age: string) => `Cũ nhất: ${age}`,
    noneWaiting: "Không có gì đang chờ",
    unavailable: "Chưa có",
    open: "Mở",
    updated: (at: string) => `Cập nhật ${at}`,
    review_assigned_to_me: "Review Queue: giao cho bạn",
    review_assigned_to_me_info: "Các tour bị giữ bạn được giao đọc và quyết định (bán hoặc trả về sửa), kèm hạn duyệt. "
      + "Không cộng vào tổng: cùng các dòng này đã nằm trong các ô Review Queue bên dưới (bộ lọc: Giao cho tôi).",
    review_waiting: "Review Queue: sẵn sàng duyệt",
    review_waiting_info: "Các bản viết lại bị cổng chất lượng giữ lại chờ người duyệt, trừ dòng bị giữ theo chính sách "
      + "(bộ lọc: pending, Without a policy hold).",
    supply_drafts: "Nội dung NCC: bản nháp chờ duyệt",
    supply_drafts_info: "Khách sạn và dịch vụ có bản nháp đang chờ duyệt, gồm cả bản nháp đầu và bản viết lại của nội "
      + "dung đã xuất bản hoặc đã cũ (bộ lọc: Có bản nháp chờ duyệt).",
    supply_no_description: "Khách sạn và dịch vụ chưa có mô tả",
    supply_no_description_info: "Booking chưa hiện chữ nào của CIS và chưa từng có bản nháp (trạng thái: No content "
      + "yet). Mục đã cũ (stale) đang chờ bản viết lại tự động nên không tính ở đây.",
    aa_content_drafts: "AA content: bản nháp",
    aa_content_drafts_info: "Các mục AA content có bản nháp chờ xuất bản (trạng thái: Draft).",
    place_cards_to_review: "Place card cần xem",
    place_cards_to_review_info: "Thẻ do mô hình soạn và tự kiểm, chưa có người xác minh (trạng thái: auto_checked). "
      + "Tồn đọng: không tính vào tổng.",
    compliance_holds: "Nội dung bị giữ (Compliance)",
    compliance_holds_info: "Cờ đang mở trên nội dung của đại lý: không có chủ đề Adventure Asia, hoặc bài về tour đã "
      + "ngừng bán.",
    tours_without_cover: "Tour đang bán chưa có ảnh bìa",
    tours_without_cover_info: "Tour đang bán chưa có ảnh bìa khách xem được (ảnh khớp đã có bản hiển thị, hoặc ảnh "
      + "bìa đã chọn cho tour tạo tay): khách thấy ảnh điểm đến hoặc ô trơn thay vào. Tồn đọng: không tính vào tổng. "
      + "Photos › Overview đếm cùng các tour này.",
    s1_decided_for_you: "Hệ thống đã quyết thay bạn: lẽ ra đã đăng",
    s1_decided_for_you_info: "Lần chạy S1 của người viết nội dung đã qua mọi bước kiểm, đang chờ bạn duyệt. Đăng tự "
      + "động đang tắt: mở danh sách, đánh dấu các dòng rồi duyệt cùng lúc. Không tính vào tổng.",
    coverShare: (have: number, total: number) => `${have}/${total} tour đang bán đã có ảnh bìa`,
  },
);
