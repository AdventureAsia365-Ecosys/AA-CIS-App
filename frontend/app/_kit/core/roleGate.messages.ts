// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/roleGate.messages.ts
// AA-1240 — the text of the kit RoleGate (core/RoleGate.tsx): the one "only <role> can …" state of every app, English
// and Vietnamese. `role` is the app's own words for who may act ("the agency owner", "an owner or editor").

import { defineMessages } from "./i18n";

export const ROLE_GATE_MESSAGES = defineMessages(
  {
    onlyChange: (role: string) => `Only ${role} can change this.`,
    onlySee: (role: string) => `Only ${role} can see this.`,
    youCanRead: "You can read it.",
    holder: (name: string) => `${name} has this role.`,
    askOwner: "Ask the owner",
    askHolder: (name: string) => `Ask ${name}`,
  },
  {
    onlyChange: (role: string) => `Chỉ ${role} mới thay đổi được mục này.`,
    onlySee: (role: string) => `Chỉ ${role} mới xem được mục này.`,
    youCanRead: "Bạn có thể đọc.",
    holder: (name: string) => `${name} đang giữ vai trò này.`,
    askOwner: "Hỏi chủ tài khoản",
    askHolder: (name: string) => `Hỏi ${name}`,
  },
);
