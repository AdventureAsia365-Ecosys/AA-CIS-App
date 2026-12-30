"use client";
// app/admin/upload/BulkBar.tsx — AA-1491: one decision for the selected rows of Duplicate Review. The confirm says what
// happens, which rows are left out and which ones to look at first.

import { Button, SPACE, useConfirm, useT } from "../../_kit";
import { useReasonRule } from "../_components/usePageLimits";
import { DR } from "./DuplicateReview.messages";
import { BULK_DECISIONS, bulkPlan, type BulkDecision, type BulkPlan } from "./reviewRows";
import type { StagingItem } from "./stagingDecisions";

function Body({ decision, plan }: { decision: BulkDecision; plan: BulkPlan }) {
  const t = useT(DR);
  const notes = [
    plan.left ? t("x_left", plan.left) : "", plan.shorter ? t("x_shorter", plan.shorter) : "",
    plan.low ? t("x_low", plan.low) : "", plan.same ? t("x_same", plan.same) : "",
  ].filter(Boolean);
  return (
    <>
      <div>{t(`w_${decision}`)}</div>
      {notes.length > 0 && <ul style={{ margin: `${SPACE.sm} 0 0`, paddingLeft: SPACE.lg, listStyle: "disc" }}>{notes.map((n) => <li key={n}>{n}</li>)}</ul>}
    </>
  );
}

export function BulkBar({ selected, sent, disabled, onRun }: {
  selected: StagingItem[]; sent: Record<string, boolean>; disabled: boolean;
  onRun: (rows: StagingItem[], decision: BulkDecision, reason: string) => void;
}) {
  const t = useT(DR);
  const rule = useReasonRule();
  const { confirm, confirmDialog } = useConfirm();

  async function ask(decision: BulkDecision, plan: BulkPlan) {
    const answer = await confirm({
      title: t(`t_${decision}`, plan.rows.length), body: <Body decision={decision} plan={plan} />, consequence: t("oneByOne"),
      confirmLabel: t(`b_${decision}`, plan.rows.length), destructive: decision === "replace", testId: "bulk-confirm",
      reason: decision === "merge"
        ? { label: t("mergeReason"), required: true, minLength: rule.min ?? undefined, maxLength: rule.max, placeholder: rule.range }
        : undefined,
    });
    if (answer) onRun(plan.rows, decision, answer.reason);
  }

  return (
    <div data-testid="bulk-actions" style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm }}>
      {BULK_DECISIONS.map((decision) => {
        const plan = bulkPlan(selected, decision, sent);
        return (
          <Button key={decision} size="sm" variant={decision === "replace" ? "primary" : "secondary"}
            disabled={disabled || plan.rows.length === 0} onClick={() => void ask(decision, plan)}>
            {t(`b_${decision}`, plan.rows.length)}
          </Button>
        );
      })}
      {confirmDialog}
    </div>
  );
}
