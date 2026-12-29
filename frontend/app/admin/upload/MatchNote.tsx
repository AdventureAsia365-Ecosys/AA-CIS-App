"use client";
// app/admin/upload/MatchNote.tsx — the note above a staged row of Duplicate Review (moved out of page.tsx, AA-1401).

import { Badge, K, SPACE, TYPE, useT, type Translator } from "../../_kit";
import { UP } from "./messages";
import type { StagingItem } from "./stagingDecisions";

// The red note above a staged row whose match takes other decisions: a deleted tour (AA-986 L2, Q6: Restore or Create
// a new tour), a tour made by hand in the content workspace (AA-1181: Bypass or Create a new tour) or a tour of
// another Provider (AA-1187: Create a new tour is offered too). AA-1401: a calm (muted) note when Replace is left out
// because an administrator or a content lead replaces this published tour (the server's replace_needs_approver).
type UpT = Translator<(typeof UP)["en"]>;

/** The red warning of a match that takes other decisions (deleted, hand-made, another provider), or null. */
function warningText(item: StagingItem, t: UpT): string | null {
  if (item.matched_deleted) {
    return t("deletedOn", item.matched_deleted_at ? item.matched_deleted_at.slice(0, 10) : t("earlierDate"));
  }
  if (item.matched_hand_made) return t("handMadeMatch");
  if (item.matched_other_provider) {
    if (item.matched_other_name) return t("otherNameMatch");
    return t("otherProviderMatch", item.existing.provider || "—", item.incoming.provider || "—");
  }
  if (item.matched_other_name) return t("otherNameMatch");
  return null;
}

/** AA-1401: Replace is left out for this caller (the server's hint), on a match that offers Replace at all. */
function needsApprover(item: StagingItem): boolean {
  return !!item.replace_needs_approver && !item.matched_deleted && !item.matched_hand_made;
}

export function MatchNote({ item }: { item: StagingItem }) {
  const t = useT(UP);
  const text = warningText(item, t);
  const approver = needsApprover(item) ? t("replaceNeedsApprover") : null;
  if (!text && !approver && !item.twice_in_file) return null;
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
      {item.twice_in_file && (
        <div data-testid="twice-in-file" style={{
          padding: `${SPACE.sm} ${SPACE.lg}`, borderBottom: `1px solid ${K.line}`, fontSize: TYPE.caption, color: K.ink,
        }}>
          <Badge tone="warning">{t("twiceInFile")}</Badge> {t("twiceInFileNote")}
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
