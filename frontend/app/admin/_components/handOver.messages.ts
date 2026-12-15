// app/admin/_components/handOver.messages.ts — AA-1406 / AA-1407 PR 3: Send for approval, Withdraw and the approver's
// warning on a content draft (EN + VI, no issue ids).
import { defineMessages } from "../../_kit/core/i18n";

export const HO = defineMessages(
  {
    send: "Send for approval",
    sending: "Sending…",
    withdraw: "Withdraw",
    withdrawing: "Withdrawing…",
    needsSave: "Save your changes first: the approver reads what is saved",
    alreadySent: "Already sent: it waits on the approver's Today",
    needsChecks: "The draft's checks must pass before you send it",
    checksWhy: (why: string) => `Not ready to send: ${why}`,
    wordingChecks: "Run the checks and let them pass before you send it",
    sentOn: (when: string) => `Sent for approval on ${when}. A change takes it back until you send it again.`,
    sentChanged: "Changed since you sent it: press Send for approval again when it is ready.",
    sentToast: "Sent for approval: it now waits on the approver's Today",
    withdrawnToast: "Withdrawn: it no longer waits on the approver's Today",
    failed: "The request failed",
    changedWarning: (when: string) => `Changed since it was sent for approval on ${when}: what you publish is not the `
      + "text that was sent. Check the changes before you publish.",
    sentInfo: (when: string) => `Sent for approval on ${when}: this is the text that was sent.`,
  },
  {
    send: "Gửi duyệt",
    sending: "Đang gửi…",
    withdraw: "Rút lại",
    withdrawing: "Đang rút lại…",
    needsSave: "Hãy lưu thay đổi trước: người duyệt đọc bản đã lưu",
    alreadySent: "Đã gửi: bản nháp đang chờ ở trang Hôm nay của người duyệt",
    needsChecks: "Bản nháp phải qua các bước kiểm trước khi gửi",
    checksWhy: (why: string) => `Chưa gửi được: ${why}`,
    wordingChecks: "Hãy chạy kiểm tra và để chúng đạt trước khi gửi",
    sentOn: (when: string) => `Đã gửi duyệt lúc ${when}. Mọi thay đổi sẽ rút lại cho tới khi bạn gửi lại.`,
    sentChanged: "Đã sửa sau khi gửi: bấm Gửi duyệt lại khi bản nháp sẵn sàng.",
    sentToast: "Đã gửi duyệt: bản nháp đang chờ ở trang Hôm nay của người duyệt",
    withdrawnToast: "Đã rút lại: bản nháp không còn chờ ở trang Hôm nay của người duyệt",
    failed: "Yêu cầu không thành công",
    changedWarning: (when: string) => `Đã sửa sau khi được gửi duyệt lúc ${when}: nội dung bạn đăng không phải bản `
      + "đã được gửi. Hãy xem các thay đổi trước khi đăng.",
    sentInfo: (when: string) => `Đã gửi duyệt lúc ${when}: đây là bản đã được gửi.`,
  },
);
