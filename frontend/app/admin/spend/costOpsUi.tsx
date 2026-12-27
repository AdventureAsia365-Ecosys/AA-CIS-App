// app/admin/cost-ops/costOpsUi.tsx — AA-665: small kit-styled pieces shared by the Cost Operations panels that are
// built on the kit (Forecast, DataForSEO runs, Jev). The other tabs of page.tsx are on the kit too since AA-1006.

import type React from "react";
import { K, sans, type Tone, SPACE, TYPE, space } from "../../_kit";

/** The gap under a panel of the Spend page (its frame is the kit Section). */
export const panelGap: React.CSSProperties = { marginBottom: space(5) };

export const noteStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, fontFamily: sans, lineHeight: 1.5 };

export const numStyle: React.CSSProperties = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" };

export const statGrid: React.CSSProperties = {
  display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 170px), 1fr))", gap: SPACE.md, marginBottom: SPACE.lg,
};

export function int(n: number | null | undefined): string {
  return n == null ? "—" : n.toLocaleString("en-US");
}

export type BudgetStatus = "over" | "warn" | "ok" | "no_budget" | "no_data";

// `label` is a key of panels.messages.ts PANELS (AA-994).
export const STATUS_META: Record<
  BudgetStatus,
  { tone: Tone; label: "statusOver" | "statusWarn" | "statusOk" | "statusNoBudget" | "statusNoData" }
> = {
  over: { tone: "danger", label: "statusOver" },
  warn: { tone: "warning", label: "statusWarn" },
  ok: { tone: "success", label: "statusOk" },
  no_budget: { tone: "neutral", label: "statusNoBudget" },
  no_data: { tone: "neutral", label: "statusNoData" },
};
