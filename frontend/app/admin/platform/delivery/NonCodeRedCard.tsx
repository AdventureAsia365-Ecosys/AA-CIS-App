"use client";
// app/admin/platform/delivery/NonCodeRedCard.tsx — AA-1273: the non-code red rate (flaky budget) card of the Overview
// tab of Platform › Delivery: each app's share of deploy runs on the default branch that went red for a reason outside
// the change, over the collector's last 30 days (root tools/delivery/non_code_red.py), against the target setting
// cis.delivery.non_code_red_target_pct (CIS 540). The colour comes from the API (`non_code_red.status`): the page never
// compares with a number of its own. Kit only.

import { SlidersHorizontal } from "lucide-react";
import { useMemo } from "react";
import { Badge, DataTable, InfoTip, K, Section, useT, type ColumnDef, type Tone, SPACE, TYPE } from "../../../_kit";
import {
  SETTINGS_HREF, fmtNum, fmtRatio1, nonCodeRedRows, type DeliveryApp, type NonCodeRed, type NonCodeRedState,
} from "@/lib/deliveryMetrics";
import { NON_CODE_RED } from "./nonCodeRed.messages";

type Row = ReturnType<typeof nonCodeRedRows>[number];
type NT = ReturnType<typeof useNonCodeRedT>;

const small = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.45 } as const;
const STATE_TONE: Record<NonCodeRedState, Tone> = { within: "success", over: "danger", few: "neutral", none: "neutral" };

function useNonCodeRedT() {
  return useT(NON_CODE_RED);
}

const count = (v: number | null | undefined) => fmtNum(v ?? null);

function causes(b: NonCodeRed | null, t: NT): string {
  if (!b) return "—";
  return t("causes", count(b.by_cause?.rerun_green), count(b.by_cause?.later_green), count(b.by_cause?.infra_step));
}

function useColumns(t: NT): ColumnDef<Row, unknown>[] {
  return useMemo(() => [
    { id: "app", header: t("colApp"), cell: ({ row: { original: r } }) => (
      <span style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink }}>{r.app.name}</span>) },
    { id: "rate", header: t("colRate"), cell: ({ row: { original: r } }) => (
      <span data-testid={`delivery-ncr-rate-${r.app.id}`} style={{ fontSize: TYPE.small, fontWeight: 600,
        color: r.state === "over" ? K.danger : K.ink, whiteSpace: "nowrap" }}>{fmtRatio1(r.block?.value)}</span>) },
    { id: "state", header: t("colState"), cell: ({ row: { original: r } }) => (
      // the test id sits on a wrapper: kit components do not pass data-* attributes down (S252 lesson)
      <span data-testid={`delivery-ncr-state-${r.app.id}`} data-state={r.state}>
        <Badge tone={STATE_TONE[r.state]}>{t(r.state)}</Badge></span>) },
    { id: "runs", header: t("colRuns"), cell: ({ row: { original: r } }) => count(r.block?.n) },
    { id: "red", header: t("colRed"), cell: ({ row: { original: r } }) => count(r.block?.red) },
    { id: "nonCode", header: t("colNonCode"), cell: ({ row: { original: r } }) => count(r.block?.non_code) },
    { id: "causes", header: t("colCauses"), cell: ({ row: { original: r } }) => (
      <span style={small}>{causes(r.block, t)}</span>) },
    // a string header: the kit's phone card and column menu name a column by its string header, else by its raw id
    // (dataTableHeader columnLabel); the column's explanation sits in the card title's InfoTip instead
    { id: "unread", header: t("colUnread"), cell: ({ row: { original: r } }) => count(r.block?.unread) },
  ], [t]);
}

/** The card's title: the name, the explanation (it also says what the Not read yet column counts) and a summary
 * badge once any app carries a block. */
function CardTitle({ t, over, any }: { t: NT; over: number; any: boolean }) {
  return (
    <span style={{ display: "inline-flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
      {t("title")} <InfoTip text={`${t("tip")} ${t("unreadTip")}`} testId="delivery-ncr-tip" />
      {any && <span data-testid="delivery-ncr-summary">
        <Badge tone={over ? "danger" : "success"}>{over ? t("overCount", over) : t("allWithin")}</Badge></span>}
    </span>
  );
}

function SettingsLink({ t }: { t: NT }) {
  return (
    <a href={SETTINGS_HREF} style={{ color: K.accentDeep, display: "inline-flex", gap: SPACE.xs, alignItems: "center",
      fontSize: TYPE.caption }} data-testid="delivery-ncr-settings">
      <SlidersHorizontal size={13} /> {t("thresholds")}</a>
  );
}

/** "30 days" and "5 %" for the description, a placeholder for a missing window or target. */
function windowAndTarget(rows: Row[], targetPct: number | undefined, t: NT): [string, string] {
  const days = rows.find((r) => r.block?.days)?.block?.days;
  const target = typeof targetPct === "number" && Number.isFinite(targetPct) ? `${targetPct} %` : t("targetUnset");
  return [days ? String(days) : "—", target];
}

/** The Overview card: one row per app, the apps over target first. Hidden while no app carries a block (a summary of a
 * collector before AA-1273), with a one-line note instead. */
export function NonCodeRedCard({ apps, targetPct }: { apps: DeliveryApp[]; targetPct: number | undefined }) {
  const t = useNonCodeRedT();
  const columns = useColumns(t);
  const rows = nonCodeRedRows(apps);
  const over = rows.filter((r) => r.state === "over").length;
  const any = rows.some((r) => r.block);
  return (
    <Section testId="delivery-non-code-red" title={<CardTitle t={t} over={over} any={any} />}
      description={any ? <span style={small}>{t("description", ...windowAndTarget(rows, targetPct, t))}</span> : undefined}
      actions={<SettingsLink t={t} />}>
      {!any ? <span style={small} data-testid="delivery-ncr-empty">{t("empty")}</span> : (
        <DataTable<Row> tableId="delivery-non-code-red" data={rows} columns={columns} getRowId={(r) => r.app.id}
          paginate={false} searchable={false} tableMinWidth={760} emptyTitle={t("none")} />
      )}
    </Section>
  );
}
