"use client";
// app/admin/upload/MatchNote.tsx — the note above a staged row of Duplicate Review (moved out of page.tsx, AA-1401).

import { K, SPACE, TYPE, useT } from "../../_kit";
import { UP } from "./messages";
import type { StagingItem } from "./stagingDecisions";

// The red note above a staged row whose match takes other decisions: a deleted tour (AA-986 L2, Q6: Restore or Create
// a new tour), a tour made by hand in the content workspace (AA-1181: Bypass or Create a new tour) or a tour of
// another Provider (AA-1187: Create a new tour is offered too). AA-1401: a calm (muted) note when Replace is left out
// because an administrator or a content lead replaces this published tour (the server's replace_needs_approver).
export function MatchNote({ item }: { item: StagingItem }) {
  const t = useT(UP);
  let text: string | null = null;
  if (item.matched_deleted) {
    text = t("deletedOn", item.matched_deleted_at ? item.matched_deleted_at.slice(0, 10) : t("earlierDate"));
  } else if (item.matched_hand_made) {
    text = t("handMadeMatch");
  } else if (item.matched_other_provider) {
    text = t("otherProviderMatch", item.existing.provider || "—", item.incoming.provider || "—");
  }
  const approver = item.replace_needs_approver && !item.matched_deleted && !item.matched_hand_made
    ? t("replaceNeedsApprover") : null;
  if (!text && !approver) return null;
  return (
    <>
      {text && (
        <div style={{
          padding: `${SPACE.sm} ${SPACE.lg}`, background: K.dangerTint, borderBottom: `1px solid ${K.line}`,
          fontSize: TYPE.caption, color: K.danger, fontWeight: 600,
        }}>
          {text}
        </div>
      )}
      {approver && (
        <div data-testid="replace-needs-approver" style={{
          padding: `${SPACE.sm} ${SPACE.lg}`, borderBottom: `1px solid ${K.line}`,
          fontSize: TYPE.caption, color: K.muted,
        }}>
          {approver}
        </div>
      )}
    </>
  );
}
