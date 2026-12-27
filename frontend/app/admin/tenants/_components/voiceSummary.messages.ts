// app/admin/tenants/_components/voiceSummary.messages.ts — AA-921 WM-28 (S300): the voice summary section of Tenant 360
// › Brand & voice, English and Vietnamese. Writer codes are shown as plain names; lint check names map to plain words.

import { defineMessages } from "../../../_kit/core/i18n";

export const VS = defineMessages(
  {
    title: "Voice summary",
    help: "A short description of how this tenant edits its drafts (tone, sentence length, words it cuts), learned "
      + "from its own edits. It describes voice only and never adds a fact; a draft that tries is quarantined. It "
      + "reaches the writers only inside an approved tenant release. Admin only; the tenant never sees it.",
    loading: "Loading the voice summary…",
    loadError: (msg: string) => `Could not load the voice summary: ${msg}`,
    switchOn: "Drafting is switched on.",
    switchOff: "Drafting is switched off for the platform.",
    writer_t2: "Tour rewrite",
    writer_t9_blog: "Blog",
    writer_t9_social: "Social",
    noSummary: "No summary",
    status_candidate: "Waiting for a release",
    status_approved: "Approved",
    status_active: "Active",
    status_rejected: "Rejected",
    status_expired: "Expired",
    status_quarantined: "Quarantined",
    edits: (signals: number, pieces: number, needSignals: number, needPieces: number) =>
      `${signals} edits on ${pieces} pieces (needs ${needSignals} on ${needPieces})`,
    editsUnknown: "Edits not counted",
    check_shape: "Too long or badly formed",
    check_constraint_only: "Tells the writer to add something",
    check_unsourced_claim: "States a fact or a promise",
    check_five_gram_overlap: "Copies tenant text or another brand",
    check_predict: "Does not explain the held-back edits",
    check_other: "Another check failed",
    drafted: (when: string, signals: number, pieces: number) =>
      `Drafted ${when} from ${signals} edits on ${pieces} pieces`,
    rejectedWhy: (reason: string) => `Reason: ${reason}`,
    candidateNext: "Next: add it to a tenant release, run its checks, then approve the release",
    draft: "Draft summary",
    queued: "Drafting queued: the summary appears here when the job finishes.",
    alreadyQueued: "Already queued a minute ago: the summary appears here when that job finishes.",
    blockOff: "Drafting is switched off.",
    openSetting: "Open the setting",
    block_not_eligible: "Not enough of this tenant's edits yet.",
    block_open: "A summary is already waiting or in use.",
    reject: "Reject",
    rejected: "Summary rejected.",
    openReleases: "Open releases",
    reasonLabel: "Reason",
    reasonHint: (range: string) => `Kept with the summary. Length: ${range}.`,
    confirmReject: "Reject summary",
    cancel: "Cancel",
  },
  {
    title: "Tóm tắt giọng văn",
    help: "Mô tả ngắn cách tenant này sửa bản nháp (giọng, độ dài câu, những từ hay cắt), học từ chính các lần sửa "
      + "của tenant. Chỉ tả giọng văn, không bao giờ thêm dữ kiện; bản nháp nào làm vậy sẽ bị cách ly. Chỉ đến được "
      + "writer khi nằm trong một bản phát hành tenant đã duyệt. Chỉ admin thấy; tenant không bao giờ thấy.",
    loading: "Đang tải tóm tắt giọng văn…",
    loadError: (msg: string) => `Không tải được tóm tắt giọng văn: ${msg}`,
    switchOn: "Việc soạn tóm tắt đang bật.",
    switchOff: "Việc soạn tóm tắt đang tắt cho toàn nền tảng.",
    writer_t2: "Viết lại tour",
    writer_t9_blog: "Blog",
    writer_t9_social: "Mạng xã hội",
    noSummary: "Chưa có tóm tắt",
    status_candidate: "Chờ bản phát hành",
    status_approved: "Đã duyệt",
    status_active: "Đang dùng",
    status_rejected: "Đã từ chối",
    status_expired: "Hết hạn",
    status_quarantined: "Bị cách ly",
    edits: (signals: number, pieces: number, needSignals: number, needPieces: number) =>
      `${signals} lần sửa trên ${pieces} bài (cần ${needSignals} trên ${needPieces})`,
    editsUnknown: "Chưa đếm lần sửa",
    check_shape: "Quá dài hoặc sai dạng",
    check_constraint_only: "Bảo writer thêm nội dung",
    check_unsourced_claim: "Nêu dữ kiện hoặc lời hứa",
    check_five_gram_overlap: "Chép văn bản tenant hoặc thương hiệu khác",
    check_predict: "Không giải thích được các lần sửa giữ lại",
    check_other: "Một kiểm tra khác không đạt",
    drafted: (when: string, signals: number, pieces: number) =>
      `Soạn lúc ${when} từ ${signals} lần sửa trên ${pieces} bài`,
    rejectedWhy: (reason: string) => `Lý do: ${reason}`,
    candidateNext: "Tiếp theo: đưa vào một bản phát hành tenant, chạy kiểm tra, rồi duyệt bản phát hành",
    draft: "Soạn tóm tắt",
    queued: "Đã xếp lượt soạn: tóm tắt hiện ở đây khi job chạy xong.",
    alreadyQueued: "Đã xếp lượt soạn trong phút vừa rồi: tóm tắt hiện ở đây khi job đó chạy xong.",
    blockOff: "Việc soạn tóm tắt đang tắt.",
    openSetting: "Mở thiết lập",
    block_not_eligible: "Tenant này chưa đủ lần sửa.",
    block_open: "Đã có một tóm tắt đang chờ hoặc đang dùng.",
    reject: "Từ chối",
    rejected: "Đã từ chối tóm tắt.",
    openReleases: "Mở bản phát hành",
    reasonLabel: "Lý do",
    reasonHint: (range: string) => `Lưu cùng tóm tắt. Độ dài: ${range}.`,
    confirmReject: "Từ chối tóm tắt",
    cancel: "Huỷ",
  },
);

const CHECKS = ["shape", "constraint_only", "unsourced_claim", "five_gram_overlap", "predict"] as const;
type CheckKey = `check_${(typeof CHECKS)[number]}` | "check_other";

/** The message key of one lint check name (an unknown name reads "another check failed"). */
export function checkKey(check: string): CheckKey {
  return (CHECKS as readonly string[]).includes(check) ? (`check_${check}` as CheckKey) : "check_other";
}
