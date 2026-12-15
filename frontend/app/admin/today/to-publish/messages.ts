// app/admin/today/to-publish/messages.ts — AA-1406: the copy of the "waiting to publish" list (EN + VI).
import { defineMessages } from "../../../_kit/core/i18n";

export const TO_PUBLISH = defineMessages(
  {
    title: "Sent for your approval",
    description: "Tour wording and facts, hotel or service copy and AA content a writer sent for approval, oldest "
      + "first. Open one to read the draft and publish it. Your own drafts and wording you approve from its Review "
      + "Queue row are not listed.",
    titleMine: "Sent for approval: yours",
    descriptionMine: "What you sent for approval. An administrator or a content lead publishes it. Saving a draft "
      + "again takes it back until you press Send for approval again.",
    colTour: "Tour or item",
    colType: "What",
    colSince: "Waiting since",
    emptyTitle: "Nothing waiting",
    emptyDescription: "No content waits for approval.",
    emptyMine: "You have nothing waiting for approval.",
    loadError: "Could not load the list.",
    back: "Today",
    count: (n: number) => `${n} waiting`,
    typeWording: "Tour wording",
    typeFacts: "Tour facts",
    typeSupply: "Hotel or service copy",
    typeAaContent: "AA content",
  },
  {
    title: "Chờ bạn duyệt",
    description: "Nội dung chữ và dữ kiện tour, nội dung khách sạn hoặc dịch vụ và nội dung AA người viết đã gửi "
      + "duyệt, cũ nhất trước. Mở một mục để đọc bản nháp và xuất bản. Không gồm bản nháp của chính bạn và nội dung "
      + "bạn duyệt từ dòng Review Queue của nó.",
    titleMine: "Đã gửi duyệt: của bạn",
    descriptionMine: "Những gì bạn đã gửi duyệt. Quản trị viên hoặc trưởng nhóm nội dung xuất bản. Lưu lại bản nháp "
      + "sẽ rút lại cho tới khi bạn bấm Gửi duyệt lần nữa.",
    colTour: "Tour hoặc mục",
    colType: "Loại",
    colSince: "Chờ từ",
    emptyTitle: "Không có gì đang chờ",
    emptyDescription: "Không có nội dung nào chờ duyệt.",
    emptyMine: "Bạn không có gì đang chờ duyệt.",
    loadError: "Không tải được danh sách.",
    back: "Hôm nay",
    count: (n: number) => `${n} đang chờ`,
    typeWording: "Nội dung chữ của tour",
    typeFacts: "Dữ kiện tour",
    typeSupply: "Nội dung khách sạn hoặc dịch vụ",
    typeAaContent: "Nội dung AA",
  },
);
