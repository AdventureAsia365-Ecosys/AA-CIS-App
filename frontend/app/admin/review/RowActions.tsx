"use client";
// app/admin/review/RowActions.tsx — AA-1302 (S315): the Actions cell of a Review Queue row: one Open button (the review
// page) and the decisions behind one "⋯" menu (kit RowMenu: Approve, Reject, Dismiss, Regenerate), instead of up to four
// buttons in two rows. The rules are the ones the cell had:
//   - Approve follows the page's Approve rule (canApproveRow) and is left out where the session's approval goes to
//     someone else (AA-1407: who the row waits for is written under the buttons, outside their one-line row, S312);
//   - Dismiss is left out on a row held for approval for a role that sends content for approval (AA-1407);
//   - Regenerate only on a row the server marked retryable (AA-728): never on a policy review;
//   - a row the daily pass closed offers only Reopen, to administrators (AA-1409).

import { ExternalLink, RotateCcw } from "lucide-react";
import { useRouter } from "next/navigation";
import { Button, K, RowMenu, SPACE, TYPE, useT, type RowMenuItem, type Translator } from "../../_kit";
import { ApproverWait } from "./AssignModal";
import { M } from "./messages";
import { Q } from "./queue.messages";
import type { ReviewItem } from "./reviewModel";

/** The page's Approve rule (the API checks the same at approve time). */
export function canApproveRow(item: ReviewItem, passLine: number | undefined): boolean {
  // AA-1404: reworded in an edited copy: Approve would put the riding back on sale (the server refuses it too)
  if (item.rewordedCopy) return false;
  // AA-1049: an elephant-riding policy review is approvable when the server says so
  if (item.policyReview && !item.human_edited) return item.policyReview.approvable;
  const failCount = (item.raw.failures || []).length;
  return item.human_edited
    ? item.revalidate_passed === true
    : passLine != null && item.score >= passLine && failCount === 0;
}

export type RowActionsProps = {
  item: ReviewItem;
  canAct: boolean;
  canReopen: boolean;
  approveRefused: boolean;
  holdsForApproval: boolean;
  passLine: number | undefined;
  userName: string | undefined;
  reopening: boolean;
  onReopen: (id: string) => void;
  onApprove: (id: string) => void;
  onReason: (action: "reject" | "dismiss", item: ReviewItem) => void;
  onRegenerate: (item: ReviewItem) => void;
};

function menuItems(p: RowActionsProps, t: Translator<typeof M.en>): RowMenuItem[] {
  const { item, holdsForApproval } = p;
  const busy = !!item.regenerating;
  const items: RowMenuItem[] = [];
  if (!p.approveRefused) {
    items.push({ label: t("approve"), disabled: busy || !canApproveRow(item, p.passLine),
      onSelect: () => p.onApprove(item.id) });
  }
  items.push({ label: t("reject"), danger: true, disabled: busy, onSelect: () => p.onReason("reject", item) });
  const dismissHidden = holdsForApproval && item.heldForApproval;
  if (!dismissHidden) items.push({ label: t("dismiss"), disabled: busy, onSelect: () => p.onReason("dismiss", item) });
  if (item.retryable) {
    items.push({ label: t("regenerate"), divider: true, disabled: busy, onSelect: () => p.onRegenerate(item) });
  }
  return items;
}

export function RowActions(p: RowActionsProps) {
  const t = useT(M);
  const tq = useT(Q);
  const router = useRouter();
  const { item } = p;
  if (item.closedAutomatically && item.raw?.review_status === "dismissed") {
    return p.canReopen ? (
      <span onClick={(e) => e.stopPropagation()}>
        <Button variant="ghost" size="sm" disabled={p.reopening} title={t("reopenTitle")}
          onClick={() => p.onReopen(item.id)}>
          <RotateCcw size={12} /> {t("reopen")}
        </Button>
      </span>
    ) : <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("closedAutoLabel")}</span>;
  }
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, alignItems: "flex-start" }}
      onClick={(e) => e.stopPropagation()}>
      <div style={{ display: "flex", gap: SPACE.xs, alignItems: "center", whiteSpace: "nowrap", flexWrap: "nowrap" }}>
        <Button variant="primary" size="sm" aria-label={tq("openAria", item.name)} testId="review-open"
          onClick={() => router.push(`/admin/review/${encodeURIComponent(item.id)}`)}>
          <ExternalLink size={12} /> {tq("open")}
        </Button>
        {p.canAct && <RowMenu items={menuItems(p, t)} label={tq("moreActions")} testId="review-row-menu" />}
      </div>
      {p.canAct && p.approveRefused && <ApproverWait a={item.assignment} viewerName={p.userName ?? ""} />}
    </div>
  );
}
