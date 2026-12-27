"use client";
// app/admin/ai-gateway/budgetCells.tsx — the shared table cells of the Budgets tab (BudgetsTab.tsx).

import { Badge, DateText, K, useT, SPACE, TYPE } from "../../_kit";
import { actorLabel, budgetTone, type SpendBudgetRow } from "@/lib/aiGateway";
import { BUDGETS, BUDGET_STATE } from "./budgets.messages";

const small = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.45 } as const;

export function Lines({ children }: { children: React.ReactNode }) {
  return <div style={{ display: "grid", gap: SPACE["2xs"], minWidth: 0 }}>{children}</div>;
}

export function StateBadge({ state, tone }: { state: string; tone?: ReturnType<typeof budgetTone> }) {
  const ts = useT(BUDGET_STATE);
  const known = state in BUDGET_STATE.en;
  // whiteSpace nowrap: a two-word state in a narrow column wrapped into a round blob (live finding F5).
  return (
    <Badge tone={tone ?? budgetTone(state)} dot={false} style={{ whiteSpace: "nowrap" }}>
      {known ? ts(state as keyof typeof BUDGET_STATE.en) : state}
    </Badge>
  );
}

/** "Last changed": who (a person's name, "Migration NNN", never a raw id) and when. */
export function ChangedCell({ row }: {
  row: Pick<SpendBudgetRow, "updated_at" | "updated_by" | "updated_by_kind" | "updated_by_name">;
}) {
  const t = useT(BUDGETS);
  const who = actorLabel(row, t("staffMember"), (ref) => t("staffLogin", ref));
  return (
    <Lines>
      <span style={small}>{who ?? "—"}</span>
      {row.updated_at && <span style={small}><DateText value={row.updated_at} relative /></span>}
    </Lines>
  );
}
