// app/admin/cost-ops/costOpsUi.tsx — AA-665: small kit-styled pieces shared by the Cost Operations panels that are
// built on the kit (Forecast, DataForSEO runs, Jev). The other tabs of page.tsx are on the kit too since AA-1006.

import type React from "react";
import { K, RADIUS, sans, type Tone, SPACE, TYPE, space } from "../../_kit";

export const panelStyle: React.CSSProperties = {
  background: K.card, border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, padding: `${SPACE.md} ${SPACE.lg}`,
  fontFamily: sans, fontSize: TYPE.small, color: K.ink, minWidth: 0, marginBottom: space(5),
};

export const noteStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, fontFamily: sans, lineHeight: 1.5 };

export const numStyle: React.CSSProperties = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" };

export function PanelTitle({ children, aside }: { children: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: SPACE.md, flexWrap: "wrap",
                  marginBottom: SPACE.sm }}>
      <h2 style={{ fontSize: TYPE.body, fontWeight: 600, margin: 0, color: K.ink }}>{children}</h2>
      {aside}
    </div>
  );
}

export function Stat({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: Tone }) {
  const colour = tone === "danger" ? K.danger : tone === "warning" ? K.amber : tone === "success" ? K.success : K.ink;
  return (
    <div style={{ ...panelStyle, marginBottom: 0, padding: `${SPACE.sm} ${SPACE.md}`, display: "flex", flexDirection: "column",
                  gap: SPACE["2xs"] }}>
      <span style={{ fontSize: TYPE.caption, color: K.muted }}>{label}</span>
      <span style={{ ...numStyle, fontSize: TYPE.h3, fontWeight: 600, color: colour }}>{value}</span>
      {sub && <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>{sub}</span>}
    </div>
  );
}

export const statGrid: React.CSSProperties = {
  display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 170px), 1fr))", gap: SPACE.md, marginBottom: SPACE.lg,
};

export function usd(n: number | null | undefined, digits = 2): string {
  if (n == null || Number.isNaN(n)) return "—";
  if (n > 0 && n < 0.01 && digits <= 2) return `$${n.toFixed(4)}`;
  return `$${n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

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
