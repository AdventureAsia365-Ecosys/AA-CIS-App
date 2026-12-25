"use client";
// app/admin/spend/CostStatement.tsx — AA-1197 slice 3: the "Statement" tab of AI & spend › Spend (`?tab=statement`).
// The whole system's cost in one UTC month: each AWS account's stored bill (basis "AWS bill", with its status), the
// providers paid outside AWS as the system's own call ledgers price them (basis "System ledger (estimate)") and the
// fixed plans of Platform › Settings (basis "Fixed plan"); totals per basis and the grand total; what was left out and
// why. Month picker (AA-1310: the last closed month of Monthly bills by default, or `?month=`; a month whose
// figures may still move says it is provisional), server-built CSV and PDF downloads.
//
// API (same-origin BFF, lib/rbac.ts "cost-statement"): GET /api/admin/cost-statement/{month}, .../csv, .../pdf.
// Never calls AWS or a vendor. AWS accounts are shown by their account ID (runtime, from the API) and a role label.

import { useQuery } from "@tanstack/react-query";
import { Download, FileText } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import {
  formatUsd, Badge, Button, Callout, DataTable, EmptyState, ErrorState, Input, K, RADIUS, SkeletonBar, SkeletonStyle, apiGet, sans,
  useFormat, useLang, useT, type ColumnDef, SPACE, TYPE,
} from "../../_kit";
import {
  BILLS_LIST_API, BILLS_LIST_KEY, downloadFile, lastClosedMonth, monthText, statusTone, type BillsResp,
} from "@/lib/awsBills";
import {
  BASES, defaultStatementMonth, isProvisional, statementFilename, statementPath, validStatementMonth,
  type Statement, type StatementRow,
} from "@/lib/costStatement";
import { currentUtcMonth } from "@/lib/platform";
import { STATEMENT } from "./costStatement.messages";

const STATUS_WORD = { estimated: "statusEstimated", final: "statusFinal", closed: "statusClosed" } as const;
const noteStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, fontFamily: sans, lineHeight: 1.5 };
const panelStyle: React.CSSProperties = {
  background: K.card, border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, padding: `${SPACE.md} ${SPACE.md}`,
  fontFamily: sans, fontSize: TYPE.small, color: K.ink, minWidth: 0,
};
const num: React.CSSProperties = {
  display: "block", textAlign: "right", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap",
};
const titleStyle: React.CSSProperties = { fontWeight: 600, fontSize: TYPE.body, fontFamily: sans };

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : "";
}

export default function CostStatement() {
  const t = useT(STATEMENT);
  const [thisMonth] = useState(() => currentUtcMonth());
  const wanted = useSearchParams().get("month");
  const [picked, setMonth] = useState<string | null>(() => (wanted && validStatementMonth(wanted, thisMonth) ? wanted : null));
  const bills = useQuery({
    queryKey: BILLS_LIST_KEY, queryFn: () => apiGet<BillsResp>(BILLS_LIST_API), staleTime: 60_000, retry: false,
  });
  const closed = lastClosedMonth(bills.data);
  const month = picked ?? closed ?? defaultStatementMonth();
  const st = useQuery({
    queryKey: ["cost-statement", month],
    queryFn: () => apiGet<Statement>(statementPath(month)),
    enabled: picked !== null || !bills.isPending,      // the opening month is known once the bills answered
    staleTime: 60_000,
    retry: false,
  });
  return (
    <div data-testid="spend-cost-statement" style={{ display: "flex", flexDirection: "column", gap: SPACE.md, minWidth: 0 }}>
      <SkeletonStyle />
      <Header month={month} thisMonth={thisMonth} onMonth={setMonth} />
      {st.isError
        ? <ErrorState message={errorText(st.error) || t("loadError")} onRetry={() => st.refetch()} />
        : st.data ? (
          <>
            {isProvisional(st.data, thisMonth) && <Provisional month={month} closed={closed} onOpen={setMonth} />}
            <Body st={st.data} />
          </>
        ) : <Skeleton />}
    </div>
  );
}

function Provisional({ month, closed, onOpen }: { month: string; closed: string | null; onOpen: (m: string) => void }) {
  const t = useT(STATEMENT);
  const lang = useLang();
  return (
    <Callout tone="warning" testId="cost-statement-provisional" title={t("provisional", monthText(month, lang))}
      actions={closed && closed !== month ? (
        <Button size="sm" variant="secondary" onClick={() => onOpen(closed)}>{t("openClosed", monthText(closed, lang))}</Button>
      ) : undefined}>
      {t("provisionalBody")}
    </Callout>
  );
}

function Skeleton() {
  return (
    <div style={{ ...panelStyle, display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      <SkeletonBar w="40%" h={16} />
      <SkeletonBar />
      <SkeletonBar w="85%" />
    </div>
  );
}

function Header({ month, thisMonth, onMonth }: { month: string; thisMonth: string; onMonth: (m: string) => void }) {
  const t = useT(STATEMENT);
  const [busy, setBusy] = useState<"csv" | "pdf" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const download = async (kind: "csv" | "pdf") => {
    setBusy(kind);
    setError(null);
    try {
      await downloadFile(statementPath(month, kind), statementFilename(month, kind));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  };
  return (
    <>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.md, alignItems: "flex-start", justifyContent: "space-between",
        minWidth: 0 }}>
        <div style={{ ...noteStyle, fontSize: TYPE.small, flex: "1 1 320px", minWidth: 0 }}>{t("intro")}</div>
        <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center", minWidth: 0 }}>
          <label style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.caption, color: K.muted,
            fontFamily: sans }}>
            {t("month")}
            <Input type="month" value={month} max={thisMonth} aria-label={t("monthAria")}
              onChange={(e) => { if (validStatementMonth(e.target.value, thisMonth)) onMonth(e.target.value); }}
              style={{ padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: RADIUS.md, border: `1px solid ${K.line}`, background: K.card,
                color: K.ink, fontSize: TYPE.small, fontFamily: sans, maxWidth: "100%", minWidth: 0 }} />
          </label>
          <Button variant="secondary" size="sm" onClick={() => download("csv")} disabled={busy !== null}>
            <Download size={13} /> {busy === "csv" ? t("downloading") : t("downloadCsv")}
          </Button>
          <Button variant="secondary" size="sm" onClick={() => download("pdf")} disabled={busy !== null}>
            <FileText size={13} /> {busy === "pdf" ? t("downloading") : t("downloadPdf")}
          </Button>
        </div>
      </div>
      {error && <div style={{ ...noteStyle, color: K.danger }}>{t("downloadFailed", error)}</div>}
    </>
  );
}

function Body({ st }: { st: Statement }) {
  const t = useT(STATEMENT);
  const { formatDateTime } = useFormat();
  return (
    <>
      {st.errors.map((e, i) => <div key={`${e.source}-${i}`} style={{ ...noteStyle, color: K.danger }}>{e.message}</div>)}
      {st.rows.length === 0
        ? <EmptyState title={t("empty")} description={t("emptyHint")} />
        : <RowsTable rows={st.rows} labels={st.basis_labels} />}
      <Totals st={st} />
      <Missing st={st} />
      <LeftOut st={st} />
      <section style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, minWidth: 0 }}>
        <div style={titleStyle}>{t("notIncludedTitle")}</div>
        {st.not_included.map((x) => <div key={x.key} style={noteStyle}><b>{x.name}</b>: {x.reason}</div>)}
      </section>
      <div style={noteStyle}>{st.rule}</div>
      <div style={noteStyle}>{t("generated", formatDateTime(st.generated_at))}</div>
    </>
  );
}

function ItemCell({ r }: { r: StatementRow }) {
  return (
    <span style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], minWidth: 0 }}>
      <span style={{ fontWeight: 600, overflowWrap: "anywhere" }}>{r.name}</span>
      {r.account_id && <span style={{ ...noteStyle, fontVariantNumeric: "tabular-nums" }}>{r.account_id}</span>}
      {r.detail && <span style={noteStyle}>{r.detail}</span>}
    </span>
  );
}

function BasisCell({ r, labels }: { r: StatementRow; labels: Statement["basis_labels"] }) {
  const t = useT(STATEMENT);
  return (
    <span style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs, alignItems: "center" }}>
      <span>{labels[r.basis] ?? r.basis_label}</span>
      {r.status && <Badge tone={statusTone(r.status)}>{t(STATUS_WORD[r.status])}</Badge>}
    </span>
  );
}

function RowsTable({ rows, labels }: { rows: StatementRow[]; labels: Statement["basis_labels"] }) {
  const t = useT(STATEMENT);
  const columns = useMemo<ColumnDef<StatementRow, unknown>[]>(() => [
    { id: "item", accessorFn: (r) => r.name, header: t("colItem"), cell: (c) => <ItemCell r={c.row.original} /> },
    { id: "basis", accessorFn: (r) => r.basis_label, header: t("colBasis"), cell: (c) => <BasisCell r={c.row.original} labels={labels} /> },
    { id: "usage", accessorFn: (r) => r.calls ?? -1, header: t("colUsage"), meta: { align: "right" },
      cell: (c) => <span style={num}>{c.row.original.calls === null ? "—"
        : t("calls", c.row.original.calls)}</span> },
    { accessorKey: "amount_usd", header: t("colAmount"), meta: { align: "right" },
      cell: (c) => <span style={{ ...num, fontWeight: 600 }} title={c.row.original.amount_exact}>
        {formatUsd(c.row.original.amount_usd)}</span> },
  ], [t, labels]);
  return (
    <DataTable<StatementRow> tableId="cost-statement" data={rows} columns={columns} getRowId={(r) => r.key}
      pageSize={100} tableMinWidth={720} />
  );
}

function Totals({ st }: { st: Statement }) {
  const t = useT(STATEMENT);
  return (
    <section aria-label={t("totals")} style={{ ...panelStyle, display: "grid",
      gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 170px), 1fr))", gap: `${SPACE.sm} ${SPACE.lg}` }}>
      {BASES.map((b) => (
        <div key={b} style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], minWidth: 0 }}>
          <span style={noteStyle}>{st.basis_labels[b]}</span>
          <span style={{ fontVariantNumeric: "tabular-nums", fontWeight: 500 }}>{formatUsd(st.totals.by_basis[b])}</span>
        </div>
      ))}
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], minWidth: 0 }}>
        <span style={noteStyle}>{t("grandTotal")}</span>
        <span data-testid="cost-statement-grand-total" style={{ fontVariantNumeric: "tabular-nums", fontWeight: 700 }}
          title={st.totals.grand_total_exact}>{formatUsd(st.totals.grand_total)}</span>
      </div>
    </section>
  );
}

function Missing({ st }: { st: Statement }) {
  const t = useT(STATEMENT);
  if (st.missing_accounts.length === 0) return null;
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, minWidth: 0 }}>
      <div style={titleStyle}>{t("missingTitle")}</div>
      {st.missing_accounts.map((m) => (
        <div key={m.account_key} style={noteStyle}>
          {m.account_id ? `${m.account_id} · ${m.label}` : m.label}:{" "}
          {m.reason === "not_configured" ? t("missingNotConfigured") : t("missingNoBill")}
        </div>
      ))}
    </section>
  );
}

function LeftOut({ st }: { st: Statement }) {
  const t = useT(STATEMENT);
  if (st.left_out.length === 0) return null;
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, minWidth: 0 }}>
      <div style={titleStyle}>{t("leftOutTitle")}</div>
      {st.left_out.map((x) => (
        <div key={x.key} style={{ ...noteStyle, display: "flex", justifyContent: "space-between", gap: SPACE.md }}>
          <span><b>{x.name}</b> ({t("calls", x.calls)}): {x.reason}</span>
          <span style={{ fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>{formatUsd(x.amount_usd)}</span>
        </div>
      ))}
    </section>
  );
}
