"use client";
// app/admin/upload/reconcile/page.tsx — AA-1415: AA Catalogue › Sheet reconcile. The content team's sheet tours next to
// the tours in CIS: counts per country (a click filters the list) and one row per tour with its status, the reason in
// words and where the sheet row is; the CSV holds the rows shown.
//
// API: GET /api/admin/sheet-reconcile (api/routers/admin_sheet_reconcile.py), one call returns every row (about a
// thousand), so the filters and the paging run in the browser on the whole list. Read only; the server keeps its answer
// for a minute. Who may open it: lib/rbac.ts PAGE_RULES /admin/upload (the people who upload tours).

import { useQuery } from "@tanstack/react-query";
import { Download, RefreshCw } from "lucide-react";
import Link from "next/link";
import { Suspense, useMemo } from "react";
import {
  Badge, Button, DataTable, EmptyState, ErrorState, FilterBar, K, KpiTile, PageFrame, PageHeader, SPACE, SkeletonBar,
  SkeletonStyle, TYPE, apiGet, downloadCsv, space, toCsv, useFormat, useT, useUrlFilters, type ColumnDef, type Translator,
} from "../../../_kit";
import {
  FILTERS, SHEET_RECONCILE_PATH, csvColumns, filterRows, sourceText,
  type CountryRow, type FieldDiff, type ReconcileReport, type ReconcileResponse, type ReconcileRow, type ReconcileStatus,
  type ReconcileWords,
} from "@/lib/sheetReconcile";
import { SR } from "./messages";

type T = Translator<typeof SR.en>;
type Tone = "success" | "warning" | "danger" | "info" | "neutral";

const STATUS_TONE: Record<ReconcileStatus, Tone> = { matched: "success", missing: "danger", off_sale: "neutral", cis_only: "info" };
const PATH = "/admin/upload/reconcile";
const note: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted };
const h2: React.CSSProperties = { fontSize: TYPE.body, fontWeight: 700, color: K.ink, margin: 0 };

export default function SheetReconcilePage() {
  return <Suspense fallback={null}><SheetReconcile /></Suspense>;
}

function SheetReconcile() {
  const t = useT(SR);
  const { get } = useUrlFilters();
  const query = useQuery({
    queryKey: ["sheet-reconcile"],
    queryFn: () => apiGet<ReconcileResponse>(SHEET_RECONCILE_PATH),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
  const report = query.data?.status === "ready" ? query.data : null;
  const filter = { q: get("q"), country: get("country"), status: get("status") };
  const rows = useMemo(() => filterRows(report?.rows ?? [], filter),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [report, filter.q, filter.country, filter.status]);
  const words = useMemo(() => wordsOf(t), [t]);

  return (
    <PageFrame>
      <SkeletonStyle />
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
            <Button variant="secondary" size="sm" onClick={() => query.refetch()} disabled={query.isFetching}>
              <RefreshCw size={13} /> {query.isFetching ? t("refreshing") : t("refresh")}
            </Button>
            <Button variant="secondary" size="sm" disabled={rows.length === 0} title={t("exportTitle")}
              onClick={() => downloadCsv(csvName(report), toCsv(rows, csvColumns(words)))}>
              <Download size={13} /> {t("exportCsv")}
            </Button>
          </div>
        }
      />
      {query.error && !query.data ? (
        <ErrorState message={(query.error as Error).message || t("loadError")} onRetry={() => query.refetch()} />
      ) : query.data?.status === "no_sheet_data" ? (
        <div data-testid="sheet-reconcile-ready"><EmptyState title={t("noDataTitle")} description={t("noDataText")} /></div>
      ) : (
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: space(5) }}>
          <ReadLine report={report} t={t} />
          <Tiles report={report} t={t} />
          <Countries report={report} loading={!report} t={t} />
          <Tours report={report} rows={rows} loading={!report} words={words} t={t} />
        </div>
      )}
    </PageFrame>
  );
}

const csvName = (report: ReconcileReport | null) => `sheet-reconcile-${(report?.as_of ?? "").slice(0, 10)}`;

/** When each side was read: the sheets (a stored copy) and CIS (now). */
function ReadLine({ report, t }: { report: ReconcileReport | null; t: T }) {
  const { formatDate, formatDateTime } = useFormat();
  if (!report) return <SkeletonBar w={320} />;
  const { read_at, files } = report.sheets;
  return (
    <div data-testid="sheet-reconcile-ready" style={note}>
      {read_at ? t("sheetsRead", formatDate(read_at), files) : t("sheetsReadUnknown", files)}
      {" · "}{t("asOf", formatDateTime(report.as_of))}
    </div>
  );
}

function Tiles({ report, t }: { report: ReconcileReport | null; t: T }) {
  const n = report?.totals;
  const value = (v: number | undefined) => (report ? v ?? 0 : undefined);
  return (
    <div style={{ display: "grid", gap: SPACE.md, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 150px), 1fr))" }}>
      <KpiTile testId="sr-sheets" size="sm" label={t("tileSheets")} value={value(n?.in_sheets)} href={PATH} />
      <KpiTile testId="sr-matched" size="sm" label={t("tileMatched")} value={value(n?.matched)} tone="success"
        href={`${PATH}?status=matched`} />
      <KpiTile testId="sr-missing" size="sm" label={t("tileMissing")} value={value(n?.missing)}
        tone={n?.missing ? "danger" : "neutral"} href={`${PATH}?status=missing`} />
      <KpiTile testId="sr-removal" size="sm" label={t("tileRemoval")} value={value(n?.removal_active)}
        tone={n?.removal_active ? "danger" : "neutral"} href={`${PATH}?status=removal_active`} />
    </div>
  );
}

function Countries({ report, loading, t }: { report: ReconcileReport | null; loading: boolean; t: T }) {
  const { get, set } = useUrlFilters();
  const columns = useMemo<ColumnDef<CountryRow, unknown>[]>(() => {
    const num = (id: keyof CountryRow, header: string, alert = false, priority?: number): ColumnDef<CountryRow, unknown> => ({
      id, header, accessorFn: (r) => r[id], meta: { align: "right", ...(priority ? { priority } : {}) },
      cell: ({ row }) => (
        <span style={{ fontVariantNumeric: "tabular-nums", color: alert && row.original[id] ? K.danger : undefined,
          fontWeight: alert && row.original[id] ? 600 : undefined }}>{row.original[id]}</span>
      ),
    });
    return [
      { id: "country", header: t("colCountry"), accessorFn: (r) => r.country,
        cell: ({ row }) => <span style={{ fontWeight: 600 }}>{row.original.country}</span> },
      num("in_sheets", t("colInSheets"), false, 1), num("matched", t("colMatched"), false, 2),
      num("missing", t("colMissing"), true, 3), num("off_sale", t("colOffSale")),
      num("removal_active", t("colRemoval"), true, 4), num("cis_only", t("colCisOnly")),
      num("differing", t("colDiffering")),
    ];
  }, [t]);
  const without = report?.countries_without_sheet ?? [];
  return (
    <section style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.sm }}>
      <h2 style={h2}>{t("byCountry")}</h2>
      <div style={note}>{t("byCountryNote")}</div>
      <DataTable<CountryRow> tableId="sheet-reconcile-countries" caption={t("byCountry")} data={report?.per_country ?? []}
        columns={columns} getRowId={(r) => r.country} rowTestId={(r) => `sr-country-${r.country}`} loading={loading}
        onRowClick={(r) => set("country", get("country") === r.country ? null : r.country)}
        paginate={false} searchable={false} compact tableMinWidth={760} emptyTitle={t("noRows")} />
      {without.length > 0 && (
        <div style={note}>{t("noSheetFor", without.map((c) => `${c.country} ${c.cis_active}`).join(", "))}</div>
      )}
    </section>
  );
}

function Tours({ report, rows, loading, words, t }: {
  report: ReconcileReport | null; rows: ReconcileRow[]; loading: boolean; words: ReconcileWords; t: T;
}) {
  const { get, setMany } = useUrlFilters();
  const filtered = !!(get("q") || get("country") || get("status"));
  const columns = useMemo(() => tourColumns(t, words), [t, words]);
  return (
    <section style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.sm }}>
      <h2 style={h2}>{t("tours")}</h2>
      <FilterBar testId="sheet-reconcile-filters" search={{ placeholder: t("search") }} selects={[
        { key: "status", label: t("colStatus"), allLabel: t("allStatuses"), width: 190,
          options: FILTERS.map((f) => ({ value: f, label: t(`f_${f}`) })) },
        { key: "country", label: t("colCountry"), allLabel: t("allCountries"), width: 180,
          options: (report?.per_country ?? []).map((c) => ({ value: c.country, label: c.country })) },
      ]} />
      <DataTable<ReconcileRow> tableId="sheet-reconcile-tours" caption={t("tours")} data={rows} columns={columns}
        getRowId={(r) => r.id} rowTestId={() => "sr-tour"} loading={loading} searchable={false} tableMinWidth={980}
        filtered={filtered} noMatchTitle={t("noMatch")} emptyTitle={t("noRows")}
        onClearFilters={() => setMany({ q: null, country: null, status: null })} />
    </section>
  );
}

function tourColumns(t: T, w: ReconcileWords): ColumnDef<ReconcileRow, unknown>[] {
  return [
    { id: "tour", header: t("colTour"), accessorFn: (r) => r.sheet_title ?? r.cis_title ?? "",
      cell: ({ row: { original: r } }) => r.sheet_title
        ? <div><div style={{ fontWeight: 600 }}>{r.sheet_title}</div><div style={note}>{r.sheet_key}</div></div>
        : <span style={{ color: K.muted }}>{t("notInSheets")}</span> },
    { id: "country", header: t("colCountry"), accessorFn: (r) => r.country, meta: { priority: 3 } },
    { id: "status", header: t("colStatus"), accessorFn: (r) => w.status(r.status), meta: { priority: 1 },
      cell: ({ row: { original: r } }) => <Badge tone={STATUS_TONE[r.status]}>{w.status(r.status)}</Badge> },
    { id: "reason", header: t("colReason"), accessorFn: (r) => w.reason(r), meta: { priority: 2 },
      cell: ({ row: { original: r } }) => (
        <div>
          <div style={{ color: r.reason === "removal_still_active" ? K.danger : undefined }}>{w.reason(r)}</div>
          {r.diffs.length > 0 && <div style={note}>{w.diffs(r)}</div>}
        </div>
      ) },
    { id: "cis", header: t("colCis"), accessorFn: (r) => r.cis_title ?? "", meta: { priority: 4 },
      cell: ({ row: { original: r } }) => <CisTour r={r} t={t} /> },
    { id: "where", header: t("colWhere"), accessorFn: (r) => sourceText(r, (n) => t("rowN", n)),
      cell: ({ row: { original: r } }) => <span style={note}>{sourceText(r, (n) => t("rowN", n)) || "—"}</span> },
  ];
}

function CisTour({ r, t }: { r: ReconcileRow; t: T }) {
  if (!r.cis_tour_id) return <span style={{ color: K.muted }}>—</span>;
  const name = r.cis_title ?? r.cis_tour_id;
  return (
    <div>
      <Link href={`/admin/master-content?tour=${encodeURIComponent(r.cis_tour_id)}`} aria-label={t("openTour", name)}
        style={{ color: K.accentDeep }}>{name}</Link>
      {r.score != null && <div style={note}>{t("score", r.score.toFixed(2))}</div>}
    </div>
  );
}

/** The words of the API's codes, for the table and the CSV. */
function wordsOf(t: T): ReconcileWords {
  return {
    status: (s) => t(`s_${s}`),
    reason: (r) => t(`r_${r.reason}`),
    diffs: (r) => r.diffs.map((d) => diffWords(d, t)).join("; "),
    columns: {
      status: t("colStatus"), country: t("colCountry"), sheet: t("colTour"), key: t("colKey"), reason: t("colReason"),
      diffs: t("colDiffs"), cis: t("colCis"), cisId: t("colCisId"), score: t("colScore"), file: t("colFile"),
      tab: t("colTab"), row: t("colRow"),
    },
  };
}

function diffWords(d: FieldDiff, t: T): string {
  const key = `d_${d.field}`;
  const field = key in SR.en ? String(t(key as "d_title")) : d.field;
  if (d.kind === "sheet_only") return t("k_sheet_only", field);
  if (d.kind === "cis_only") return t("k_cis_only", field);
  if (d.kind === "no_day_headings") return t("k_no_day_headings", field, d.sheet ?? 0);
  return d.sheet != null && d.cis != null ? t("k_differs_values", field, d.sheet, d.cis) : t("k_differs", field);
}
