// app/security/messages.ts
// AA-1366 — the Security page's messages. English is the source; the Vietnamese side must carry every key (tsc).
import { defineMessages } from "../_kit/core/i18n";

export const SECURITY_MESSAGES = defineMessages(
  {
    title: "Security",
    description: "Your password and your authenticator app for signing in to the staff apps.",
    back: "CIS Admin",
    signInTitle: "Confirm it's you",
    signInBody:
      "To change how you sign in, sign in once more. You will see the usual Adventure Asia sign-in page; then you come back here for a few minutes.",
    signInButton: "Confirm it's me",
    loading: "Loading…",
    unavailable: "The sign-in service did not answer. Try again in a minute.",
    retry: "Try again",
    noAccess: "This account has no staff access. Ask an administrator.",
    backendDown: "CIS did not answer. Try again in a minute.",
    staleSignIn: "That sign-in was not a fresh one. Choose \"Confirm it's me\" and sign in again with your password or code.",
    sessionLeft: (minutes: number) => `This security session ends in about ${minutes} min.`,
    endSession: "Done",
    account: "Account",
    signedInWith: "This sign-in used",
    amrEmail: "an e-mail code",
    amrPassword: "a password",
    amrTotp: "an authenticator code",
    testAccount: "This is a test account: you can look at this page, but sign-in settings cannot be changed here.",
    previewSession: "Preview sessions cannot change sign-in settings.",
    // Authenticator
    totpTitle: "Authenticator app",
    totpOn: "On",
    totpOff: "Not set up",
    totpOnBody:
      "You sign in with your password and the 6-digit code from your authenticator app. The e-mail code is no longer offered to you.",
    totpOffBody:
      "You sign in with a code sent to your e-mail. Administrators need an authenticator app (Google Authenticator, Microsoft Authenticator, 1Password, ...).",
    totpSetUp: "Set up authenticator",
    totpReset: "Replace (new phone)",
    totpRemove: "Remove",
    scanTitle: "1. Scan the QR code",
    scanBody: "In your authenticator app tap + and scan this code. It adds an entry named “AA Staff”.",
    qrAlt: "QR code to add this account to an authenticator app",
    manualKey: "Can't scan? Enter this setup key instead (time based):",
    copyKey: "Copy key",
    copied: "Copied",
    codeTitle: "2. Type the 6-digit code",
    codeLabel: "Code from the app",
    codeHint: "The code changes every 30 seconds.",
    verify: "Verify code",
    passwordTitle: "3. Choose your password",
    passwordBody:
      "With an authenticator you sign in with a password and the code. Choose a long password and keep it in your password manager.",
    newPassword: "New password",
    repeatPassword: "The same password again",
    currentPassword: "Current password",
    currentPasswordOptional: "Current password (only if you have one)",
    currentPasswordHint: "Leave empty if you never had a password.",
    turnOn: "Turn on authenticator",
    replaceDone: "Your new authenticator is now the one that works. The old entry on your previous phone stops working.",
    enrolDone:
      "Authenticator is on. Sign out and sign in again with your password and the code: from now on the e-mail code is not offered to you.",
    signOutNow: "Sign out and sign in again",
    cancel: "Cancel",
    // Password
    passwordSectionTitle: "Password",
    passwordSectionBody: "Change the password you use together with your authenticator code.",
    passwordNeedsTotp: "You choose a password when you set up the authenticator app.",
    changePassword: "Change password",
    savePassword: "Save password",
    passwordChanged: "Password changed. Use the new one from your next sign-in.",
    // Remove
    removeTitle: "Remove the authenticator?",
    removeBody:
      "You will sign in with an e-mail code again and your password will stop working. Setting up an authenticator again later needs the tech lead's help, because nobody will know that password. Administrators need an authenticator when the company switches the rule on.",
    removeConfirm: "Remove authenticator",
    removeDone: "Authenticator removed. Next time you sign in with an e-mail code.",
    // Errors
    errCodeRefused: "That code is not right. Wait for the next code in the app and try again.",
    errCodeFormat: "Type the 6 digits from the app.",
    errCurrentPassword: "The current password is not right.",
    errPasswordUnknown:
      "Your account has a password nobody knows (for example after an authenticator was removed), so it cannot be replaced here. If you know your current password, type it above. Otherwise ask the tech lead to set up your authenticator with you.",
    errStartAgain: "Your sign-in settings changed or this set-up expired. Start the set-up again.",
    errPasswordRules: "The password does not meet the rules.",
    errPasswordMismatch: "The two passwords are not the same.",
    errPasswordNeeded: "Type the password.",
    errRateLimited: "Too many attempts. Wait a few minutes and try again.",
    errSessionExpired: "This security session ended. Confirm it's you again.",
    errVerifyFirst: "Verify a code from the app first.",
    errNeedsTotp: "Set up the authenticator first; you choose your password in that step.",
    errFailed: "Something went wrong and nothing was changed. Try again.",
    errRolledBack: "The change did not finish and was undone. Try again.",
    errNotRecorded: "The change was made, but the audit log did not record it. Tell the tech lead.",
  },
  {
    title: "Bảo mật",
    description: "Mật khẩu và ứng dụng xác thực của bạn để đăng nhập các ứng dụng nhân viên.",
    back: "CIS Admin",
    signInTitle: "Xác nhận là bạn",
    signInBody:
      "Để đổi cách đăng nhập, hãy đăng nhập thêm một lần. Bạn sẽ thấy trang đăng nhập Adventure Asia quen thuộc, rồi quay lại đây trong vài phút.",
    signInButton: "Xác nhận là tôi",
    loading: "Đang tải…",
    unavailable: "Dịch vụ đăng nhập chưa trả lời. Hãy thử lại sau một phút.",
    retry: "Thử lại",
    noAccess: "Tài khoản này không có quyền nhân viên. Hãy hỏi quản trị viên.",
    backendDown: "CIS chưa trả lời. Hãy thử lại sau một phút.",
    staleSignIn: "Lần đăng nhập đó không phải lần đăng nhập mới. Hãy chọn \"Xác nhận là tôi\" và đăng nhập lại bằng mật khẩu hoặc mã.",
    sessionLeft: (minutes: number) => `Phiên bảo mật này kết thúc sau khoảng ${minutes} phút.`,
    endSession: "Xong",
    account: "Tài khoản",
    signedInWith: "Lần đăng nhập này dùng",
    amrEmail: "mã gửi qua e-mail",
    amrPassword: "mật khẩu",
    amrTotp: "mã từ ứng dụng xác thực",
    testAccount: "Đây là tài khoản kiểm thử: bạn xem được trang này nhưng không đổi được cách đăng nhập ở đây.",
    previewSession: "Phiên xem trước không đổi được cách đăng nhập.",
    totpTitle: "Ứng dụng xác thực",
    totpOn: "Đã bật",
    totpOff: "Chưa cài",
    totpOnBody:
      "Bạn đăng nhập bằng mật khẩu và mã 6 số từ ứng dụng xác thực. Mã gửi qua e-mail không còn được đề nghị cho bạn.",
    totpOffBody:
      "Bạn đăng nhập bằng mã gửi tới e-mail. Quản trị viên cần một ứng dụng xác thực (Google Authenticator, Microsoft Authenticator, 1Password, ...).",
    totpSetUp: "Cài ứng dụng xác thực",
    totpReset: "Thay (điện thoại mới)",
    totpRemove: "Gỡ",
    scanTitle: "1. Quét mã QR",
    scanBody: "Trong ứng dụng xác thực, bấm + và quét mã này. Ứng dụng thêm một mục tên “AA Staff”.",
    qrAlt: "Mã QR để thêm tài khoản này vào ứng dụng xác thực",
    manualKey: "Không quét được? Nhập khoá cài đặt này (theo thời gian):",
    copyKey: "Chép khoá",
    copied: "Đã chép",
    codeTitle: "2. Nhập mã 6 số",
    codeLabel: "Mã từ ứng dụng",
    codeHint: "Mã đổi sau mỗi 30 giây.",
    verify: "Kiểm tra mã",
    passwordTitle: "3. Chọn mật khẩu",
    passwordBody:
      "Khi có ứng dụng xác thực, bạn đăng nhập bằng mật khẩu và mã. Hãy chọn một mật khẩu dài và lưu trong trình quản lý mật khẩu.",
    newPassword: "Mật khẩu mới",
    repeatPassword: "Nhập lại mật khẩu",
    currentPassword: "Mật khẩu hiện tại",
    currentPasswordOptional: "Mật khẩu hiện tại (chỉ khi bạn có)",
    currentPasswordHint: "Để trống nếu bạn chưa từng có mật khẩu.",
    turnOn: "Bật ứng dụng xác thực",
    replaceDone: "Ứng dụng xác thực mới đã dùng được. Mục cũ trên điện thoại trước không còn dùng được.",
    enrolDone:
      "Đã bật ứng dụng xác thực. Hãy đăng xuất rồi đăng nhập lại bằng mật khẩu và mã: từ nay mã e-mail không còn được đề nghị cho bạn.",
    signOutNow: "Đăng xuất và đăng nhập lại",
    cancel: "Huỷ",
    passwordSectionTitle: "Mật khẩu",
    passwordSectionBody: "Đổi mật khẩu bạn dùng cùng mã từ ứng dụng xác thực.",
    passwordNeedsTotp: "Bạn chọn mật khẩu khi cài ứng dụng xác thực.",
    changePassword: "Đổi mật khẩu",
    savePassword: "Lưu mật khẩu",
    passwordChanged: "Đã đổi mật khẩu. Dùng mật khẩu mới từ lần đăng nhập sau.",
    removeTitle: "Gỡ ứng dụng xác thực?",
    removeBody:
      "Bạn sẽ đăng nhập lại bằng mã e-mail và mật khẩu sẽ không còn dùng được. Muốn cài lại ứng dụng xác thực sau này thì cần tech lead giúp, vì không ai biết mật khẩu đó. Quản trị viên cần ứng dụng xác thực khi công ty bật quy định này.",
    removeConfirm: "Gỡ ứng dụng xác thực",
    removeDone: "Đã gỡ ứng dụng xác thực. Lần sau bạn đăng nhập bằng mã e-mail.",
    errCodeRefused: "Mã chưa đúng. Hãy chờ mã kế tiếp trong ứng dụng rồi thử lại.",
    errCodeFormat: "Hãy nhập 6 chữ số từ ứng dụng.",
    errCurrentPassword: "Mật khẩu hiện tại chưa đúng.",
    errPasswordUnknown:
      "Tài khoản của bạn có một mật khẩu không ai biết (ví dụ sau khi gỡ ứng dụng xác thực), nên không đổi được ở đây. Nếu bạn biết mật khẩu hiện tại, hãy nhập ở trên. Nếu không, hãy nhờ tech lead cùng bạn cài ứng dụng xác thực.",
    errStartAgain: "Cách đăng nhập của bạn vừa thay đổi hoặc lần cài này đã hết hạn. Hãy cài lại từ đầu.",
    errPasswordRules: "Mật khẩu chưa đạt quy định.",
    errPasswordMismatch: "Hai mật khẩu không giống nhau.",
    errPasswordNeeded: "Hãy nhập mật khẩu.",
    errRateLimited: "Thử quá nhiều lần. Hãy chờ vài phút rồi thử lại.",
    errSessionExpired: "Phiên bảo mật đã kết thúc. Hãy xác nhận lại là bạn.",
    errVerifyFirst: "Hãy kiểm tra một mã từ ứng dụng trước.",
    errNeedsTotp: "Hãy cài ứng dụng xác thực trước; bạn chọn mật khẩu ở bước đó.",
    errFailed: "Có lỗi và chưa có gì thay đổi. Hãy thử lại.",
    errRolledBack: "Thay đổi chưa xong và đã được hoàn lại. Hãy thử lại.",
    errNotRecorded: "Thay đổi đã thực hiện nhưng nhật ký kiểm toán chưa ghi được. Hãy báo tech lead.",
  },
);

export type SecurityMessageKey = keyof typeof SECURITY_MESSAGES.en;

/** The message of a refusal `reason` from /api/auth/security/* (unknown -> the generic failure). */
export function reasonMessage(reason: string | null | undefined, rolledBack?: boolean | null): SecurityMessageKey {
  if (rolledBack) return "errRolledBack";
  switch (reason) {
    case "code_refused": return "errCodeRefused";
    case "code_format": return "errCodeFormat";
    case "current_password_wrong": return "errCurrentPassword";
    case "password_unknown": return "errPasswordUnknown";
    case "state_changed":
    case "start_again": return "errStartAgain";
    case "password_rules": return "errPasswordRules";
    case "password_needed": return "errPasswordNeeded";
    case "rate_limited": return "errRateLimited";
    case "session_expired":
    case "signin_needed": return "errSessionExpired";
    case "verify_first": return "errVerifyFirst";
    case "needs_totp_first": return "errNeedsTotp";
    case "test_account": return "testAccount";
    case "preview_session": return "previewSession";
    case "backend": return "backendDown";
    default: return "errFailed";
  }
}
