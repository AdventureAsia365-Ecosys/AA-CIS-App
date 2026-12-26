// app/admin/tenant-qa/slate/messages.ts — Tenant content QA › Slate in English and Vietnamese. AA-1309: the section's
// copy lives here (it was in atom-curation/messages.ts) and says what a proposal is in plain words.

import { defineMessages } from "../../../_kit/core/i18n";

/** What became of a proposal (acp_shared.subject.state). */
export const SLATE_STATE = defineMessages(
  { proposed: "Proposed", picked: "Picked", used: "Used", cut: "Declined" },
  { proposed: "Đã đề xuất", picked: "Đã chọn", used: "Đã dùng", cut: "Đã từ chối" },
);

export const SLATE_STATE_HINT = defineMessages(
  {
    proposed: "The planner suggested it; the tenant has not acted on it",
    picked: "The tenant chose to write it",
    used: "It became a written piece",
    cut: "The tenant declined it",
  },
  {
    proposed: "Hệ thống gợi ý; tenant chưa xử lý",
    picked: "Tenant đã chọn viết",
    used: "Đã thành một bài viết",
    cut: "Tenant đã từ chối",
  },
);

export const SLATE_PAGE = defineMessages(
  {
    title: "Slate",
    description:
      "The topics proposed to each tenant per channel, and what became of them. Pick a tenant to see its slate.",
    about:
      "Each topic was scored and cleared the lowest score its channel accepts before it was proposed. A tenant sees and acts on its own slate only, in the Content studio of its agency app, Create › Social.",
    chooseTenant: "Choose a tenant",
    selectTenant: "Choose a tenant",
    selectTenantBody: "A slate belongs to one tenant.",
    counts: "Proposals by state",
    stateFilter: "State",
    activeOnly: "Picked and used",
    allStates: "Every state",
    kindFilter: "Covers",
    allKinds: "Moments and journeys",
    moment: "One moment",
    journey: "A journey",
    momentHint: "One place or moment",
    journeyHint: "Several days of one tour",
    seedFilter: "Written from",
    anySeed: "Any place",
    seedMismatch: "Another place or country",
    search: "Search topics and tours",
    emptyTitle: "No proposals yet",
    emptyDescription: "A topic is proposed to this tenant once it clears the lowest score of a channel.",
    noneInState: "No proposal matches",
    noneInStateBody: "Nothing was picked or used yet, or the filters exclude it. Show every state to see the proposals.",
    colChannel: "Channel",
    colState: "State",
    colScore: "Score",
    colKind: "Covers",
    colTopic: "Topic",
    colTour: "Tour",
    colSeed: "Written from",
    colProposed: "Proposed on",
    moreTours: (n: number) => `+${n} more`,
    moments: (n: number) => (n === 1 ? "1 moment" : `${n} moments`),
    untitledJourney: "Untitled journey",
    untitledMoment: "Untitled moment",
    scoreNote: "The score is the one the topic had when it was proposed; it is not calculated again.",
    seedNote:
      "The tour moment the post is written from. Once a topic is picked, the one it was written from. A warning marks another place or country than the topic.",
    tours: (n: number) => (n === 1 ? "Tour" : `Tours (${n})`),
    loading: "Loading…",
  },
  {
    title: "Slate",
    description: "Các chủ đề được đề xuất cho từng tenant theo kênh, và kết quả của chúng. Chọn một tenant để xem slate.",
    about:
      "Mỗi chủ đề đã được chấm điểm và đạt mức điểm thấp nhất mà kênh chấp nhận trước khi được đề xuất. Tenant chỉ thấy và xử lý slate của mình, trong Content studio của app đại lý, Create › Social.",
    chooseTenant: "Chọn một tenant",
    selectTenant: "Chọn một tenant",
    selectTenantBody: "Mỗi slate thuộc về một tenant.",
    counts: "Số đề xuất theo trạng thái",
    stateFilter: "Trạng thái",
    activeOnly: "Đã chọn và đã dùng",
    allStates: "Mọi trạng thái",
    kindFilter: "Phạm vi",
    allKinds: "Khoảnh khắc và hành trình",
    moment: "Một khoảnh khắc",
    journey: "Một hành trình",
    momentHint: "Một địa điểm hoặc khoảnh khắc",
    journeyHint: "Nhiều ngày của một tour",
    seedFilter: "Viết từ",
    anySeed: "Mọi địa điểm",
    seedMismatch: "Địa điểm hoặc nước khác",
    search: "Tìm chủ đề và tour",
    emptyTitle: "Chưa có đề xuất nào",
    emptyDescription: "Một chủ đề được đề xuất cho tenant này khi đạt mức điểm thấp nhất của một kênh.",
    noneInState: "Không có đề xuất nào khớp",
    noneInStateBody: "Chưa có gì được chọn hoặc dùng, hoặc bộ lọc đã loại ra. Xem mọi trạng thái để thấy các đề xuất.",
    colChannel: "Kênh",
    colState: "Trạng thái",
    colScore: "Điểm",
    colKind: "Phạm vi",
    colTopic: "Chủ đề",
    colTour: "Tour",
    colSeed: "Viết từ",
    colProposed: "Ngày đề xuất",
    moreTours: (n: number) => `+${n} tour khác`,
    moments: (n: number) => `${n} khoảnh khắc`,
    untitledJourney: "Hành trình chưa đặt tên",
    untitledMoment: "Khoảnh khắc chưa đặt tên",
    scoreNote: "Điểm là điểm của chủ đề lúc được đề xuất; không tính lại.",
    seedNote:
      "Khoảnh khắc tour mà bài được viết từ đó. Khi chủ đề đã được chọn, đây là khoảnh khắc đã dùng để viết. Cảnh báo cho biết địa điểm hoặc nước khác với chủ đề.",
    tours: (n: number) => (n === 1 ? "Tour" : `Các tour (${n})`),
    loading: "Đang tải…",
  },
);
