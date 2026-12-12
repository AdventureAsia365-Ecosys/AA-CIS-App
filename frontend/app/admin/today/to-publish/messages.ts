// app/admin/today/to-publish/messages.ts — AA-1406: the copy of the "waiting to publish" list (EN + VI).
import { defineMessages } from "../../../_kit/core/i18n";

export const TO_PUBLISH = defineMessages(
  {
    title: "Sent for your approval",
    description: "Tour wording a writer sent for approval and open fact drafts, oldest first. Open one to read the "
      + "draft and publish it. Your own drafts and wording you approve from its Review Queue row are not listed.",
    titleMine: "Sent for approval: yours",
    descriptionMine: "What you sent for approval and your open fact drafts. An administrator or a content lead "
      + "publishes them. Saving the wording again takes it back until you press Send for approval again.",
    colTour: "Tour",
    colType: "What",
    colSince: "Waiting since",
    emptyTitle: "Nothing waiting",
    emptyDescription: "No tour content waits for approval.",
    emptyMine: "You have nothing waiting for approval.",
    loadError: "Could not load the list.",
    back: "Today",
    count: (n: number) => `${n} waiting`,
    typeWording: "Tour wording",
    typeFacts: "Tour facts",
  },
  {
    title: "Chờ bạn duyệt",
    description: "Nội dung tour người viết đã gửi duyệt và bản nháp dữ kiện đang mở, cũ nhất trước. Mở một mục để đọc "
      + "bản nháp và xuất bản. Không gồm bản nháp của chính bạn và nội dung bạn duyệt từ dòng Review Queue của nó.",
    titleMine: "Đã gửi duyệt: của bạn",
    descriptionMine: "Những gì bạn đã gửi duyệt và bản nháp dữ kiện đang mở của bạn. Quản trị viên hoặc trưởng nhóm "
      + "nội dung xuất bản. Lưu lại phần chữ sẽ rút lại cho tới khi bạn bấm Gửi duyệt lần nữa.",
    colTour: "Tour",
    colType: "Loại",
    colSince: "Chờ từ",
    emptyTitle: "Không có gì đang chờ",
    emptyDescription: "Không có nội dung tour nào chờ duyệt.",
    emptyMine: "Bạn không có gì đang chờ duyệt.",
    loadError: "Không tải được danh sách.",
    back: "Hôm nay",
    count: (n: number) => `${n} đang chờ`,
    typeWording: "Nội dung chữ của tour",
    typeFacts: "Dữ kiện tour",
  },
);
