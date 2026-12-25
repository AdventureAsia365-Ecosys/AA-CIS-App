"use client";
// app/admin/spend/AwsBills.tsx — AA-1197 slice 1: the "Monthly bills" tab of AI & spend › Spend (`?tab=bills`).
// The monthly AWS bill of each ecosystem account as Cost Explorer reports it, stored by the daily aws_bill_refresh job:
// one table row per account x month (total, net, tax, credits, Marketplace, status, fetched, a PDF button), a drawer
// with the lines grouped by service and by billing entity, the server-built CSV and PDF of the stored bill (slice 3:
// a closed month's PDF is sealed by its SHA-256, shown in the drawer), and "Close month" (administrator only, a final
// month only, confirm dialog; the backend audits it and the table guard freezes the month).
//
// API (same-origin BFF, lib/rbac.ts "aws-bills"): GET /api/admin/aws-bills, GET .../{account}/{month},
// GET .../{account}/{month}/csv, GET .../{account}/{month}/pdf, POST .../refresh (spend.write), POST .../{account}/{month}/close (admin, Cognito).
// Reads never call AWS. Accounts are shown by their AWS account ID (runtime, from the API) and a role label.

import { useMutation, useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { CloudDownload, Download, FileText, Lock } from "lucide-react";
import { useMemo, useState } from "react";
import {
  formatUsd, ApiError, Badge, Button, ConfirmModal, DataTable, Drawer, EmptyState, ErrorState, K, RADIUS, SkeletonBar,
  SkeletonStyle, WriteOnly, apiGet, apiSend, downloadCsv, sans, useAdminIdentity, useFormat, useLang, useT,
  type ColumnDef, SPACE, TYPE,
} from "../../_kit";
import {
  BILLS_LIST_API, BILLS_LIST_KEY, accountText, billPath, billRows, canClose, csvFilename, downloadFile, lastClosedMonth, monthText, officialTotal, pdfFilename, sealNote,
  statusTone, type BillAccount, type BillDetail, type BillGroup, type BillRow, type BillStatus, type BillsResp,
} from "@/lib/awsBills";
import InvoicePanel from "./AwsBillInvoice";
import { INVOICE } from "./awsBillInvoice.messages";
import { BILLS } from "./awsBills.messages";

const STATUS_WORD: Record<BillStatus, "statusEstimated" | "statusFinal" | "statusClosed"> = {
  estimated: "statusEstimated", final: "statusFinal", closed: "statusClosed",
};
type MoneyKey = "unblended_total" | "net_unblended_total" | "tax_total" | "credit_total" | "marketplace_total";

const noteStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, fontFamily: sans, lineHeight: 1.5 };
const panelStyle: React.CSSProperties = {
  background: K.card, border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, padding: `${SPACE.md} ${SPACE.md}`,
  fontFamily: sans, fontSize: TYPE.small, color: K.ink, minWidth: 0,
};
const num: React.CSSProperties = {
  display: "block", textAlign: "right", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap",
};
const tabular: React.CSSProperties = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" };

function StatusBadge({ status }: { status: BillStatus }) {
  const t = useT(BILLS);
  return <Badge tone={statusTone(status)}>{t(STATUS_WORD[status])}</Badge>;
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

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : "";
}

export default function AwsBills() {
  const qc = useQueryClient();
  const [open, setOpen] = useState<{ account: string; month: string } | null>(null);
  const bills = useQuery({
    queryKey: BILLS_LIST_KEY,
    queryFn: () => apiGet<BillsResp>(BILLS_LIST_API),
    staleTime: 60_000,
    retry: false,
  });
  return (
    <div data-testid="spend-aws-bills" style={{ display: "flex", flexDirection: "column", gap: SPACE.md, minWidth: 0 }}>
      <SkeletonStyle />
      <BillsHeader data={bills.data} />
      <BillsBody bills={bills} onOpen={(r) => setOpen({ account: r.account_key, month: r.month })} />
      <BillDrawer open={open} onClose={() => setOpen(null)}
        onClosed={() => qc.invalidateQueries({ queryKey: BILLS_LIST_KEY })} />
    </div>
  );
}

function BillsHeader({ data }: { data: BillsResp | undefined }) {
  const t = useT(BILLS);
  const refresh = useMutation({
    mutationFn: () => apiSend<{ job_id: string; created: boolean }>("/api/admin/aws-bills/refresh", { method: "POST" }),
  });
  const lang = useLang();
  const closed = lastClosedMonth(data);
  const waiting = (data?.accounts ?? []).filter(notReadYet);
  return (
    <>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.md, alignItems: "flex-start", justifyContent: "space-between",
        minWidth: 0 }}>
        <div style={{ ...noteStyle, fontSize: TYPE.small, flex: "1 1 320px", minWidth: 0 }}>
          {t("intro")}
          {data && <div style={{ marginTop: SPACE.xs }}>{t("settingsLine", data.settings.close_day,
            data.settings.refresh_enabled)}</div>}
          {closed && <div data-testid="spend-aws-bills-closed">{t("closedMonth", monthText(closed, lang))}</div>}
        </div>
        <WriteOnly>
          <Button variant="secondary" size="sm" onClick={() => refresh.mutate()} disabled={refresh.isPending}
            title={t("refreshTitle")}>
            <CloudDownload size={13} /> {refresh.isPending ? t("refreshing") : t("refresh")}
          </Button>
        </WriteOnly>
      </div>
      {refresh.isSuccess && <div style={{ ...noteStyle, color: K.success }}>{t("refreshQueued")}</div>}
      {refresh.isError && <div style={{ ...noteStyle, color: K.danger }}>{t("refreshFailed", errorText(refresh.error))}</div>}
      {waiting.length > 0 && <div style={noteStyle}>{t("notConfigured", waiting.map((a) => a.label).join(", "))}</div>}
    </>
  );
}

function notReadYet(a: BillAccount): boolean {
  return a.refreshed && !a.configured;
}

function BillsBody({ bills, onOpen }: { bills: UseQueryResult<BillsResp>; onOpen: (r: BillRow) => void }) {
  const t = useT(BILLS);
  const rows = useMemo(() => billRows(bills.data), [bills.data]);
  if (bills.isError) {
    if (bills.error instanceof ApiError && bills.error.status === 503) return <div style={panelStyle}>{t("notMigrated")}</div>;
    return <ErrorState message={errorText(bills.error) || t("loadError")} onRetry={() => bills.refetch()} />;
  }
  if (!bills.data) return <Skeleton />;
  if (rows.length === 0) return <EmptyState title={t("empty")} description={t("emptyHint")} />;
  return <BillsTable rows={rows} onOpen={onOpen} />;
}

function money(key: MoneyKey, header: string, strong = false): ColumnDef<BillRow, unknown> {
  return {
    accessorKey: key,
    header,
    meta: { align: "right" },
    cell: (c) => <span style={{ ...num, fontWeight: strong ? 600 : 400 }}>{formatUsd(c.row.original[key])}</span>,
  };
}

function AccountCell({ r }: { r: BillRow }) {
  return (
    <span style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], minWidth: 0 }}>
      <span style={{ fontWeight: 600 }}>{r.label}</span>
      {r.account_id && <span style={{ ...noteStyle, ...tabular }}>{r.account_id}</span>}
    </span>
  );
}

function MonthCell({ r }: { r: BillRow }) {
  const t = useT(BILLS);
  const lang = useLang();
  return (
    <span style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"] }}>
      <span>{monthText(r.month, lang)}</span>
      {(r.revisions ?? 1) > 1 && <span style={noteStyle}>{t("revision", r.revision)}</span>}
    </span>
  );
}

function FetchedCell({ at }: { at: string | null }) {
  const { formatDateTime } = useFormat();
  return <span style={{ ...noteStyle, whiteSpace: "nowrap" }}>{at ? formatDateTime(at) : "—"}</span>;
}

function BillsTable({ rows, onOpen }: { rows: BillRow[]; onOpen: (r: BillRow) => void }) {
  const t = useT(BILLS);
  const columns = useMemo<ColumnDef<BillRow, unknown>[]>(() => [
    { id: "account", accessorFn: (r) => accountText(r.label, r.account_id), header: t("colAccount"),
      cell: (c) => <AccountCell r={c.row.original} /> },
    { id: "month", accessorFn: (r) => r.month, header: t("colMonth"), cell: (c) => <MonthCell r={c.row.original} /> },
    { id: "total", accessorFn: (r) => officialTotal(r), header: t("colTotal"), meta: { align: "right" },
      cell: (c) => <TotalCell r={c.row.original} /> },
    money("net_unblended_total", t("colNet")),
    money("tax_total", t("colTax")),
    money("credit_total", t("colCredits")),
    money("marketplace_total", t("colMarketplace")),
    { id: "status", accessorFn: (r) => r.status, header: t("colStatus"),
      cell: (c) => <StatusBadge status={c.row.original.status} /> },
    { id: "fetched", accessorFn: (r) => r.fetched_at ?? "", header: t("colFetched"),
      cell: (c) => <FetchedCell at={c.row.original.fetched_at} /> },
    { id: "pdf", header: "", enableSorting: false, cell: (c) => <RowPdfButton r={c.row.original} /> },
  ], [t]);
  return (
    <DataTable<BillRow>
      tableId="aws-bills"
      data={rows}
      columns={columns}
      getRowId={(r) => `${r.account_key}:${r.month}`}
      pageSize={50}
      onRowClick={onOpen}
      tableMinWidth={900}
    />
  );
}

/** The month's official figure (AA-1277: the reseller invoice amount when one is approved, marked), else the Cost
 *  Explorer total; a mark when a recorded invoice waits for approval. */
function TotalCell({ r }: { r: BillRow }) {
  const t = useT(INVOICE);
  return (
    <span style={{ ...num, display: "flex", flexDirection: "column", alignItems: "flex-end", gap: SPACE["2xs"] }}>
      <span style={{ fontWeight: 600 }}>{formatUsd(officialTotal(r))}</span>
      {r.invoice && <span style={noteStyle} title={t("tableMarkTitle")}>{t("tableMark")}</span>}
      {!r.invoice && r.invoice_pending && <span style={{ ...noteStyle, color: K.amber }}>{t("pendingMark")}</span>}
    </span>
  );
}

/** The PDF of one row's bill, without opening the drawer (the click does not reach the row). */
function RowPdfButton({ r }: { r: BillRow }) {
  const t = useT(BILLS);
  const pdf = usePdfDownload();
  return (
    <span onClick={(e) => e.stopPropagation()} style={{ display: "inline-flex" }}>
      <Button variant="ghost" size="sm" onClick={() => pdf.download(r)} disabled={pdf.busy}
        title={pdf.error ? t("downloadFailed", pdf.error) : t("downloadPdfTitle")} aria-label={t("downloadPdfTitle")}>
        <FileText size={13} /> {t("pdf")}
      </Button>
    </span>
  );
}

/** Download the server-built PDF of a stored bill under the server's file name; `mismatch` is set when the server said
 *  the rendering differs from its sealed copy (X-Pdf-Seal, forwarded by the admin BFF). */
function usePdfDownload() {
  const [error, setError] = useState<string | null>(null);
  const [mismatch, setMismatch] = useState(false);
  const [busy, setBusy] = useState(false);
  const download = async (b: Pick<BillRow, "account_key" | "month" | "revision" | "status">) => {
    setError(null);
    setMismatch(false);
    setBusy(true);
    try {
      const got = await downloadFile(billPath(b.account_key, b.month, { pdf: true, revision: b.revision }),
        pdfFilename(b));
      setMismatch(got.seal === "mismatch");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return { download, busy, error, mismatch };
}

/** Download the server-built CSV of a stored bill (the BFF forwards Content-Type only, so the name is set here). */
function useCsvDownload() {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const download = async (b: BillDetail) => {
    setError(null);
    setBusy(true);
    try {
      const res = await fetch(billPath(b.account_key, b.month, { csv: true, revision: b.revision }));
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      downloadCsv(csvFilename(b), await res.text());
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return { download, busy, error };
}

function BillDrawer({ open, onClose, onClosed }: {
  open: { account: string; month: string } | null; onClose: () => void; onClosed: () => void;
}) {
  const t = useT(BILLS);
  const lang = useLang();
  const qc = useQueryClient();
  const key = ["aws-bill", open?.account, open?.month] as const;
  const bill = useQuery({
    queryKey: key,
    queryFn: () => apiGet<BillDetail>(billPath(open!.account, open!.month)),
    enabled: !!open,
    retry: false,
  });
  const csv = useCsvDownload();
  const pdf = usePdfDownload();
  const [confirm, setConfirm] = useState(false);
  const b = bill.data;
  return (
    <Drawer open={!!open} onClose={onClose} width={560} testId="aws-bill-drawer"
      title={b ? t("drawerTitle", b.label, monthText(b.month, lang)) : t("loadingBill")}
      footer={b && <DrawerFooter b={b} csv={csv} pdf={pdf} onClose={() => setConfirm(true)} />}>
      {bill.isError
        ? <ErrorState message={errorText(bill.error) || t("loadError")} onRetry={() => bill.refetch()} />
        : b ? <BillDetailView b={b} csvError={csv.error ?? pdf.error} pdfMismatch={pdf.mismatch}
          onChanged={() => { qc.invalidateQueries({ queryKey: key }); onClosed(); }} /> : <Skeleton />}
      {b && <CloseDialog b={b} open={confirm} queryKey={key} onCancel={() => setConfirm(false)}
        onDone={() => { setConfirm(false); onClosed(); }} />}
    </Drawer>
  );
}

function DrawerFooter({ b, csv, pdf, onClose }: {
  b: BillDetail; csv: ReturnType<typeof useCsvDownload>; pdf: ReturnType<typeof usePdfDownload>; onClose: () => void;
}) {
  const t = useT(BILLS);
  const { role } = useAdminIdentity();
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, justifyContent: "flex-end" }}>
      <Button variant="secondary" size="sm" onClick={() => csv.download(b)} disabled={csv.busy}>
        <Download size={13} /> {csv.busy ? t("downloading") : t("downloadCsv")}
      </Button>
      <Button variant="secondary" size="sm" onClick={() => pdf.download(b)} disabled={pdf.busy}>
        <FileText size={13} /> {pdf.busy ? t("downloading") : t("downloadPdf")}
      </Button>
      {canClose(role, b.status, b.invoice_pending) && (
        <WriteOnly>
          <Button variant="danger" size="sm" onClick={onClose}><Lock size={13} /> {t("closeMonth")}</Button>
        </WriteOnly>
      )}
    </div>
  );
}

function BillDetailView({ b, csvError, pdfMismatch, onChanged }: {
  b: BillDetail; csvError: string | null; pdfMismatch: boolean; onChanged: () => void;
}) {
  const t = useT(BILLS);
  const ti = useT(INVOICE);
  const { role } = useAdminIdentity();
  return (
    <div data-testid="aws-bill-detail" style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center" }}>
        <StatusBadge status={b.status} />
        {b.account_id && <span style={{ ...noteStyle, ...tabular }}>{b.account_id}</span>}
        {b.revision > 1 && <span style={noteStyle}>{t("revision", b.revision)}</span>}
      </div>
      <BillTimes b={b} />
      <SealLine b={b} />
      <InvoicePanel b={b} onChanged={onChanged} />
      <Totals b={b} />
      <Groups title={t("byService")} groups={b.by_service} />
      <Groups title={t("byEntity")} groups={b.by_billing_entity} />
      {csvError && <div style={{ ...noteStyle, color: K.danger }}>{t("downloadFailed", csvError)}</div>}
      {pdfMismatch && <div style={{ ...noteStyle, color: K.danger }}>{t("sealMismatchDownload")}</div>}
      {b.status === "final" && role !== "admin" && <div style={noteStyle}>{t("closeAdminOnly")}</div>}
      {b.status === "final" && role === "admin" && b.invoice_pending && <div style={noteStyle}>{ti("closeWaits")}</div>}
    </div>
  );
}

/** The seal of a closed month's PDF as the server compared it: sealed, pending, unresolved, or a red mismatch. */
function SealLine({ b }: { b: BillDetail }) {
  const t = useT(BILLS);
  const note = sealNote(b.pdf_seal);
  if (!note || !b.pdf_seal) return null;
  const sha = b.pdf_seal.sha256 ?? "";
  return (
    <div data-testid="aws-bill-seal" style={{ ...noteStyle, display: "flex", flexWrap: "wrap", gap: SPACE.xs,
      alignItems: "center", overflowWrap: "anywhere", color: note.alarm ? K.danger : K.muted }}>
      {note.alarm && <Badge tone="danger">{t("sealMismatchBadge")}</Badge>}
      <span>{t(note.key, sha)}</span>
    </div>
  );
}

function BillTimes({ b }: { b: BillDetail }) {
  const t = useT(BILLS);
  const { formatDateTime } = useFormat();
  const parts = [
    b.fetched_at ? t("fetchedAt", formatDateTime(b.fetched_at)) : null,
    b.final_at && b.status !== "estimated" ? t("finalAt", formatDateTime(b.final_at)) : null,
    b.closed_at ? t("closedAt", formatDateTime(b.closed_at)) : null,
  ].filter(Boolean);
  return <div style={noteStyle}>{parts.join(" · ")}</div>;
}

function CloseDialog({ b, open, queryKey, onCancel, onDone }: {
  b: BillDetail; open: boolean; queryKey: readonly unknown[]; onCancel: () => void; onDone: () => void;
}) {
  const t = useT(BILLS);
  const lang = useLang();
  const qc = useQueryClient();
  const close = useMutation({
    mutationFn: () => apiSend<BillDetail>(billPath(b.account_key, b.month, { close: true }), { method: "POST" }),
    onSuccess: (closed) => {
      qc.setQueryData(queryKey, closed);
      onDone();
    },
  });
  const monthName = monthText(b.month, lang);
  return (
    <ConfirmModal
      open={open}
      onClose={() => { close.reset(); onCancel(); }}
      onConfirm={() => close.mutate()}
      title={t("closeTitle", monthName)}
      body={t("closeBody", accountText(b.label, b.account_id), monthName, formatUsd(officialTotal(b)))}
      confirmLabel={t("closeConfirm")}
      destructive
      busy={close.isPending}
      error={close.isError ? t("closeFailed", errorText(close.error)) : null}
      testId="aws-bill-close-confirm"
    />
  );
}

function Totals({ b }: { b: BillDetail }) {
  const t = useT(BILLS);
  const items: [string, number, boolean][] = [
    [t("totalUnblended"), b.unblended_total, true],
    [t("totalNet"), b.net_unblended_total, false],
    [t("colTax"), b.tax_total, false],
    [t("colCredits"), b.credit_total, false],
    [t("totalRefunds"), b.refund_total, false],
    [t("colMarketplace"), b.marketplace_total, false],
  ];
  return (
    <section aria-label={t("totals")} style={{ ...panelStyle, display: "grid",
      gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 150px), 1fr))", gap: `${SPACE.sm} ${SPACE.lg}` }}>
      {items.map(([label, value, strong]) => (
        <div key={label} style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], minWidth: 0 }}>
          <span style={noteStyle}>{label}</span>
          <span style={{ ...tabular, fontWeight: strong ? 700 : 500 }}>{formatUsd(value)}</span>
        </div>
      ))}
    </section>
  );
}

function Groups({ title, groups }: { title: string; groups: BillGroup[] }) {
  const t = useT(BILLS);
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, minWidth: 0 }}>
      <div style={{ fontWeight: 600, fontSize: TYPE.body, fontFamily: sans }}>{title}</div>
      {groups.length === 0 ? <div style={noteStyle}>{t("noLines")}</div> : groups.map((g) => <Group key={g.key} g={g} />)}
    </section>
  );
}

function Group({ g }: { g: BillGroup }) {
  return (
    <div style={{ ...panelStyle, padding: `${SPACE.sm} ${SPACE.md}`, display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: SPACE.md, minWidth: 0 }}>
        <span style={{ fontWeight: 600, overflowWrap: "anywhere", minWidth: 0 }}>{g.key}</span>
        <span style={{ ...tabular, fontWeight: 600 }} title={g.unblended_exact}>{formatUsd(g.unblended)}</span>
      </div>
      {g.record_types.map((r) => (
        <div key={r.record_type} style={{ ...noteStyle, display: "flex", justifyContent: "space-between", gap: SPACE.md }}>
          <span>{r.record_type}</span>
          <span style={tabular} title={r.unblended_exact}>{formatUsd(r.unblended)}</span>
        </div>
      ))}
    </div>
  );
}
