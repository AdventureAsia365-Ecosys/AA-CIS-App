"use client";
// app/admin/review/RowReason.tsx — AA-1302 (S315): why a Review Queue row waits, as words in the page's language (the
// T2 journey: the reason is text, not a tooltip). The headline and the hint come from the same inputs as the API's
// English label and hint (lib/reviewTabs.ts blockReason / hintKey), so the Vietnamese view shows no English sentence.

import { K, SPACE, TYPE, useT } from "../../_kit";
import { blockReason, hintKey } from "@/lib/reviewTabs";
import { FIELD } from "./messages";
import { Q } from "./queue.messages";
import { BLOCK_STYLE, type ReviewItem } from "./reviewModel";

type FieldKey = keyof typeof FIELD.en;

function useBlockText(item: ReviewItem): string | null {
  const t = useT(Q);
  const tf = useT(FIELD);
  const b = item.block;
  if (!b) return null;
  const failures = Array.isArray(item.raw.failures) ? (item.raw.failures as { code?: string; field?: string }[]) : [];
  const r = blockReason(b.kind, item.codes, failures, item.score);
  if (r.kind === "needs_human") return t("blockNeedsHuman", r.why.map((w) => t(w)).join(", "));
  if (r.kind === "hard") {
    const label = (f: string) => (f in FIELD.en ? tf(f as FieldKey) : f);
    const where = r.where.length ? r.where.map((w) => t("blockHardIn", w.code, label(w.field))) : r.codes;
    return t("blockHard", where.join(", "));
  }
  if (r.kind === "low_quality") return t("blockLow", r.score != null ? r.score.toFixed(1) : "—");
  return t("blockOther");
}

/** The block headline (coloured by its kind) and, when Regenerate cannot fix the row, what to do instead. */
export function RowReason({ item }: { item: ReviewItem }) {
  const t = useT(Q);
  const text = useBlockText(item);
  const hint = item.retryable ? null : hintKey(item.raw.failure_class);
  const look = item.block ? BLOCK_STYLE[item.block.kind] : null;
  return (
    <>
      {text && look && (
        <span data-testid="review-row-reason" style={{ fontSize: TYPE.caption, fontWeight: 700,
          padding: `${SPACE["2xs"]} ${SPACE.sm}`, borderRadius: 6, background: look.bg, color: look.color,
          border: `1px solid ${look.border}`, maxWidth: 360 }}>
          {text}
        </span>
      )}
      {hint && (
        <span style={{ fontSize: TYPE.caption, color: K.muted, lineHeight: 1.4, maxWidth: 360 }}>{t(hint)}</span>
      )}
    </>
  );
}
