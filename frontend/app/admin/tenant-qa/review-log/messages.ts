// app/admin/tenant-qa/review-log/messages.ts — Tenant content QA › Review log in English and Vietnamese. AA-1309: plain
// names instead of the pipeline's own stage and check names; the codes stay on hover (useCheckName.ts).

import { defineMessages } from "../../../_kit/core/i18n";

/** A check of a tour rewrite, by the last part of its code. */
export const CHECK = defineMessages(
  {
    META_TOO_SHORT: "Search description too short",
    SEO_META_TOO_LONG: "Search description too long",
    SEO_TITLE_TOO_LONG: "Search title too long",
    META_INCOMPLETE_SENTENCE: "Search description is not a full sentence",
    BRAND_SEO_META_VIOLATION: "Search description breaks a brand rule",
    FORBIDDEN_WORD: "Forbidden word",
    MISSING_FIELD: "A section is missing",
    t2_day_count_vs_master: "Number of days differs from our tour",
    novel_numeric_claim: "Number not in our tour",
    service_level_claim: "Service promise not in our tour",
    elephant_riding: "Elephant riding (held by policy)",
    atomize: "Tour could not be split into moments",
  },
  {
    META_TOO_SHORT: "Mô tả tìm kiếm quá ngắn",
    SEO_META_TOO_LONG: "Mô tả tìm kiếm quá dài",
    SEO_TITLE_TOO_LONG: "Tiêu đề tìm kiếm quá dài",
    META_INCOMPLETE_SENTENCE: "Mô tả tìm kiếm chưa thành câu",
    BRAND_SEO_META_VIOLATION: "Mô tả tìm kiếm vi phạm quy tắc thương hiệu",
    FORBIDDEN_WORD: "Từ bị cấm",
    MISSING_FIELD: "Thiếu một phần nội dung",
    t2_day_count_vs_master: "Số ngày khác với tour của AA",
    novel_numeric_claim: "Con số không có trong tour của AA",
    service_level_claim: "Lời hứa dịch vụ không có trong tour của AA",
    elephant_riding: "Cưỡi voi (giữ theo chính sách)",
    atomize: "Không tách được tour thành các khoảnh khắc",
  },
);

/** The part of the tour a finding is in. */
export const TOUR_PART = defineMessages(
  {
    name: "the tour name", subtitle: "the subtitle", summary: "the summary", description: "the description",
    highlights: "the highlights", itinerary: "the itinerary", itineraries: "the itinerary", inclusions: "the inclusions",
    exclusions: "the exclusions", seo_title: "the search title", meta_description: "the search description",
    seo_meta: "the search description", seo_meta_description: "the search description",
  },
  {
    name: "tên tour", subtitle: "phụ đề", summary: "tóm tắt", description: "mô tả", highlights: "điểm nổi bật",
    itinerary: "lịch trình", itineraries: "lịch trình", inclusions: "phần bao gồm", exclusions: "phần không bao gồm",
    seo_title: "tiêu đề tìm kiếm", meta_description: "mô tả tìm kiếm", seo_meta: "mô tả tìm kiếm",
    seo_meta_description: "mô tả tìm kiếm",
  },
);

/** Where an escalation stands (review_queue.review_status). */
export const REVIEW_STATE = defineMessages(
  { pending: "Waiting", approved: "Approved", dismissed: "Dismissed", superseded: "Replaced by a newer version", rejected: "Rejected" },
  { pending: "Đang chờ", approved: "Đã duyệt", dismissed: "Đã bỏ qua", superseded: "Đã thay bằng phiên bản mới", rejected: "Đã từ chối" },
);

export const LOG = defineMessages(
  {
    pageTitle: "Review log",
    pageDescription:
      "What the automatic checks found in tenant content, across every tenant. Tenants always receive their content and see none of this.",
    // escalations
    reviewTitle: "Tour rewrites sent to a person",
    reviewIntro:
      "The automatic repairs could not clear these. Open one to see what was found, or go straight to the sentences to correct.",
    noEscalations: "No tour rewrite was sent to a person.",
    noEscalationsHere: "None match the filters.",
    noChannelHere: "A tour rewrite belongs to no channel, so this list ignores the channel filter.",
    colTenant: "Tenant",
    colTour: "Tour",
    colChecks: "What was found",
    colStatus: "Status",
    colCreated: "Created",
    colAct: "Next step",
    correct: "Correct the sentences",
    noAction: "—",
    foundCount: (n: number) => (n === 1 ? "1 finding" : `${n} findings`),
    afterRepairs: (n: number) => `Still found after ${n} automatic ${n === 1 ? "repair" : "repairs"}.`,
    inSection: (field: string) => `in ${field}`,
    // totals
    aggTitle: "How the pieces did",
    aggIntro: "Every social piece in the filters. One piece at a time is in",
    quality: "Content quality",
    noStats: "No numbers yet",
    nothingYet: "Nothing matches the filters.",
    totalPieces: "Pieces",
    published: "Published",
    byChannel: "By channel",
    noChannel: "No channel yet.",
    topGatesAll: "Gates that failed most",
    noGateFailures: "No gate failed.",
    // by tenant and channel
    telemetryTitle: "By tenant and channel",
    warn: "With warnings",
    warnMeans: "= delivered with a note that does not stop it;",
    held: "Held",
    heldMeans: "= delivered, but it cannot be published as it is;",
    retry: "Written again",
    retryMeans: "= needed a second attempt.",
    noTelemetry: "No pieces",
    colChannel: "Channel",
    colTotal: "Pieces",
    colFailed: "Failed",
    colPublish: "Published",
    colExport: "Downloaded",
    topGatesByChannel: "Gates that failed most, by channel",
    block: "blocks",
    warnBadge: "warns",
  },
  {
    pageTitle: "Nhật ký duyệt",
    pageDescription:
      "Những gì các kiểm tra tự động tìm thấy trong nội dung của mọi tenant. Tenant luôn nhận được nội dung và không thấy phần này.",
    reviewTitle: "Bản viết lại tour cần người xử lý",
    reviewIntro:
      "Các lần sửa tự động không xử lý được. Mở một dòng để xem đã tìm thấy gì, hoặc đi thẳng tới các câu cần sửa.",
    noEscalations: "Không có bản viết lại tour nào cần người xử lý.",
    noEscalationsHere: "Không có dòng nào khớp bộ lọc.",
    noChannelHere: "Bản viết lại tour không thuộc kênh nào, nên danh sách này bỏ qua bộ lọc kênh.",
    colTenant: "Tenant",
    colTour: "Tour",
    colChecks: "Đã tìm thấy",
    colStatus: "Trạng thái",
    colCreated: "Ngày tạo",
    colAct: "Việc tiếp theo",
    correct: "Sửa các câu",
    noAction: "—",
    foundCount: (n: number) => `${n} phát hiện`,
    afterRepairs: (n: number) => `Vẫn còn sau ${n} lần sửa tự động.`,
    inSection: (field: string) => `trong ${field}`,
    aggTitle: "Kết quả của các bài",
    aggIntro: "Mọi bài mạng xã hội trong bộ lọc. Xem từng bài ở",
    quality: "Chất lượng nội dung",
    noStats: "Chưa có số liệu",
    nothingYet: "Không có gì khớp bộ lọc.",
    totalPieces: "Số bài",
    published: "Đã đăng",
    byChannel: "Theo kênh",
    noChannel: "Chưa có kênh nào.",
    topGatesAll: "Các cổng trượt nhiều nhất",
    noGateFailures: "Không có cổng nào trượt.",
    telemetryTitle: "Theo tenant và kênh",
    warn: "Có cảnh báo",
    warnMeans: "= đã giao kèm một ghi chú không chặn;",
    held: "Bị giữ",
    heldMeans: "= đã giao nhưng chưa đăng được như hiện tại;",
    retry: "Viết lại",
    retryMeans: "= cần lần viết thứ hai.",
    noTelemetry: "Không có bài nào",
    colChannel: "Kênh",
    colTotal: "Số bài",
    colFailed: "Thất bại",
    colPublish: "Đã đăng",
    colExport: "Đã tải về",
    topGatesByChannel: "Các cổng trượt nhiều nhất, theo kênh",
    block: "chặn",
    warnBadge: "cảnh báo",
  },
);
