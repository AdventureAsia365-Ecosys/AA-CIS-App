// app/_kit/passwordField.messages.ts
// AA-1366 follow-up (S303) — the show / hide control of the password field (app/_kit/PasswordField.tsx), English and
// Vietnamese. Dictionary files (`messages.ts`, `*.messages.ts`) are the only frontend files where Vietnamese may appear.

import { defineMessages } from "./core/i18n";

export const PASSWORD_FIELD_MESSAGES = defineMessages(
  {
    show: "Show password",
    hide: "Hide password",
  },
  {
    show: "Hiện mật khẩu",
    hide: "Ẩn mật khẩu",
  },
);
