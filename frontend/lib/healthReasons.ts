// lib/healthReasons.ts — AA-1300: the ONE way the console says why an app has its status (the app rows and the drawer of
// Ecosystem status, the services grid). The API sends `reasons` (codes with their values,
// api/services/health_reasons.py) next to `reason` (English): the codes are worded here in the UI language. An answer
// without codes, or with one this page does not know, is shown as `reason`, whole.

import type { Lang } from "../app/_kit/core/i18n.ts";
import { HEALTH_REASONS, type ReasonValues } from "./healthReasons.messages.ts";

export type HealthReason = ReasonValues & { code: string };

export interface Reasoned {
  reason?: string | null;
  /** null / absent: an API older than the codes, or a part of the reason has none */
  reasons?: HealthReason[] | null;
}

/** Each part of the reason in `lang`, or null when the codes cannot say all of it. */
export function reasonParts(h: Reasoned | null | undefined, lang: Lang): string[] | null {
  const words = HEALTH_REASONS[lang] as Readonly<Record<string, string | ((v: ReasonValues) => string)>>;
  if (!h?.reasons?.length || !h.reasons.every((r) => Object.hasOwn(words, r.code))) return null;
  return h.reasons.map((r) => {
    const m = words[r.code];
    return typeof m === "function" ? m(r) : m;
  });
}

/** The reason as one text ("" when there is none). */
export function reasonText(h: Reasoned | null | undefined, lang: Lang): string {
  return reasonParts(h, lang)?.join("; ") ?? h?.reason ?? "";
}
