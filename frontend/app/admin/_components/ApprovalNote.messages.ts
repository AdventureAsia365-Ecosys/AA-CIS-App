// app/admin/_components/ApprovalNote.messages.ts — AA-1407: who approves, in place of a publish button the API would
// refuse (English and Vietnamese). The API's own message is the fallback for a code this file does not know.

import { defineMessages } from "../../_kit/core/i18n";

export const AN = defineMessages(
  {
    // AA-1406: a tour's wording is handed over with Send for approval; a fact or supply draft waits once it is saved
    approvalRequired: "Waiting for approval: an administrator or a content lead publishes this. Save your work (for a tour's wording, also press Send for approval); it then waits for them on Today.",
    twoPersonRequired: "Two-person publishing is on: a content lead or an administrator publishes this version.",
    samePerson: "Two-person publishing is on: you wrote this version, so someone else publishes it.",
    heldForApproval: "This version waits for an administrator or a content lead, who publish or close it.",
    unpublishApproval: "An administrator or a content lead takes content off Booking.",
    waitingFor: (who: string, due: string) => `Waiting for ${who}${due ? `, due ${due}` : ""}`,
    waitingForApprover: "Waiting for an administrator or a content lead",
    approverPublishes: "An approver publishes",
  },
  {
    approvalRequired: "Đang chờ duyệt: quản trị viên hoặc trưởng nhóm nội dung sẽ đăng nội dung này. Hãy lưu bài (với phần chữ của tour, bấm thêm Gửi duyệt); bài sẽ chờ họ ở trang Hôm nay.",
    twoPersonRequired: "Đang bật đăng hai người: trưởng nhóm nội dung hoặc quản trị viên sẽ đăng phiên bản này.",
    samePerson: "Đang bật đăng hai người: bạn đã viết phiên bản này nên người khác sẽ đăng.",
    heldForApproval: "Phiên bản này chờ quản trị viên hoặc trưởng nhóm nội dung đăng hoặc đóng.",
    unpublishApproval: "Quản trị viên hoặc trưởng nhóm nội dung mới gỡ nội dung khỏi Booking.",
    waitingFor: (who: string, due: string) => `Đang chờ ${who}${due ? `, hạn ${due}` : ""}`,
    waitingForApprover: "Đang chờ quản trị viên hoặc trưởng nhóm nội dung",
    approverPublishes: "Người duyệt sẽ đăng",
  },
);
