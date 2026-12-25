// lib/pageLimits.messages.ts — AA-1255: how a page names the length of a reason (lib/pageLimits.ts), English and
// Vietnamese. The words are dropped into a page's own sentence: "20 to 500 characters, kept in the history."

import { defineMessages } from "../app/_kit/core/i18n";

export const PAGE_LIMIT_MESSAGES = defineMessages(
  {
    range: (min: number, max: number) => `${min} to ${max} characters`,
    upTo: (max: number) => `up to ${max} characters`,
  },
  {
    range: (min: number, max: number) => `${min} đến ${max} ký tự`,
    upTo: (max: number) => `tối đa ${max} ký tự`,
  },
);
