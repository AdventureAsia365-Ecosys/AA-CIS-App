"use client";
// app/admin/content-workspace/skus/page.tsx — AA-1427 step 2: the Tour SKUs list, for the first fill. Views: Missing
// (active tours without a SKU), Conflicts (a SKU two or more tours share, grouped by SKU), All. Type the new SKUs in
// the rows, write one reason, Check (DRY RUN: each row's outcome, a taken SKU names its tour), then Save. Later
// changes happen in the tour editor's SKU field (the tour name opens it). View New format (AA-1482): NewFormat.tsx.
//
// API: GET / POST /api/admin/content-workspace/skus, GET …/options (BFF → api/routers/admin_content_workspace.py,
// logic services/content_workspace/sku.py). Loaded on open, on a filter change and after a save: no polling.

import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useCallback, useMemo, useState } from "react";
import {
  Badge, Button, DataTable, Input, K, KpiTile, PageFrame, PageHeader, Select, Tabs, ToastProvider, apiGet, apiSend,
  useCanWrite, useT, useToast, type ColumnDef, SPACE, TYPE,
} from "../../../_kit";
import { CW_API, CW_PAGE, tourHref, type Options } from "@/lib/contentWorkspace";
import {
  SKU_VIEWS, bulkItems, listError, skuFormatProblem, skuReportUrl, type BulkResult, type BulkRowResult,
  type SkuReport, type SkuRow, type SkuView,
} from "@/lib/tourSku";
import { SKU_MSG } from "../sku.messages";
import { NewFormat } from "./NewFormat";
import { NEW_FORMAT_MSG } from "./newFormat.messages";
import { useReasonRule } from "../../_components/usePageLimits";

type Tr = ReturnType<typeof useT<typeof SKU_MSG.en>>;
const NEW_FORMAT = "new_format";
interface Filters { view: SkuView; country: string; q: string }
const VIEW_LABEL = { missing: "viewMissing", conflicts: "viewConflicts", all: "viewAll" } as const;

export default function TourSkusPage() {
  return <ToastProvider><TourSkus /></ToastProvider>;
}

function Kpis({ data, t }: { data: SkuReport | undefined; t: Tr }) {
  return (
    <div style={{ display: "grid", gap: SPACE.md, gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 180px), 1fr))",
      marginBottom: SPACE.lg }}>
      <KpiTile label={t("kpiActive")} value={data?.active} />
      <KpiTile label={t("kpiWith")} value={data?.with_sku} />
      <KpiTile label={t("kpiMissing")} value={data?.missing} valueTone={data?.missing ? "warning" : undefined} />
      <KpiTile label={t("kpiConflicts")} value={data?.conflict_tours}
        valueTone={data?.conflict_tours ? "danger" : undefined} />
    </div>
  );
}

function outcomeTone(o: BulkRowResult["outcome"]): "success" | "neutral" | "danger" {
  if (o === "set") return "success";
  return o === "unchanged" ? "neutral" : "danger";
}

function ResultCell({ res, t }: { res: BulkRowResult | undefined; t: Tr }) {
  if (!res) return null;
  return (
    <span style={{ display: "grid", gap: SPACE["2xs"] }}>
      <Badge tone={outcomeTone(res.outcome)}>{t(`outcome_${res.outcome}` as const)}</Badge>
      {res.message && <span style={{ fontSize: TYPE.caption, color: K.muted, overflowWrap: "anywhere" }}>
        {res.message}</span>}
    </span>
  );
}

function NewSkuCell({ row, value, onChange, writer, t }: {
  row: SkuRow; value: string; onChange: (id: string, v: string) => void; writer: boolean; t: Tr;
}) {
  const problem = skuFormatProblem(value);
  return (
    <span style={{ display: "grid", gap: SPACE["2xs"] }}>
      <Input size="sm" value={value} maxLength={60} disabled={!writer} aria-label={`${t("colNew")}: ${row.name ?? ""}`}
        placeholder={row.sku ?? ""} onChange={(e) => onChange(row.tour_id, e.target.value)} />
      {problem && <span role="alert" style={{ fontSize: TYPE.caption, color: K.danger }}>{t(problem)}</span>}
    </span>
  );
}

function useColumns(typed: Record<string, string>, onType: (id: string, v: string) => void, writer: boolean,
  results: Record<string, BulkRowResult>, t: Tr) {
  return useMemo<ColumnDef<SkuRow, unknown>[]>(() => [
    { accessorKey: "name", header: t("colTour"), cell: (c) => (
      <Link href={tourHref(c.row.original.tour_id)} style={{ color: K.accentDeep, overflowWrap: "anywhere" }}>
        {c.row.original.name ?? c.row.original.tour_id}</Link>) },
    { accessorKey: "country", header: t("colCountry"), cell: (c) => c.row.original.country ?? "—" },
    { accessorKey: "sku", header: t("colSku"), cell: (c) => c.row.original.sku ?? "—" },
    { accessorKey: "shared_by", header: t("colShared"), cell: (c) => (c.row.original.shared_by > 1
      ? <Badge tone="danger">{t("sharedBy", c.row.original.shared_by)}</Badge> : "—") },
    { id: "new", header: t("colNew"), cell: (c) => (
      <NewSkuCell row={c.row.original} value={typed[c.row.original.tour_id] ?? ""} onChange={onType} writer={writer}
        t={t} />) },
    { id: "result", header: "", cell: (c) => <ResultCell res={results[c.row.original.tour_id]} t={t} /> },
  ], [t, typed, onType, writer, results]);
}

function FilterControls({ filters, onChange, countries, t }: {
  filters: Filters; onChange: (f: Partial<Filters>) => void; countries: Options["countries"]; t: Tr;
}) {
  return (
    <span style={{ display: "inline-flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
      <Input value={filters.q} placeholder={t("search")} aria-label={t("search")} size="sm"
        onChange={(e) => onChange({ q: e.target.value })} />
      <Select value={filters.country} size="sm" aria-label={t("colCountry")}
        options={[{ value: "", label: t("allCountries") }, ...countries.map((c) => ({ value: c.iso2, label: c.name }))]}
        onChange={(e) => onChange({ country: e.target.value })} />
    </span>
  );
}

function useSkuData(filters: Filters, page: { index: number; size: number }) {
  const options = useQuery({ queryKey: ["content-workspace-options"], retry: false,
    queryFn: () => apiGet<Options>(`${CW_API}/options`) });
  const url = skuReportUrl({ ...filters, limit: page.size, offset: page.index * page.size });
  const report = useQuery({ queryKey: ["tour-skus", url], queryFn: () => apiGet<SkuReport>(url),
    placeholderData: keepPreviousData, retry: false });
  return { report, countries: options.data?.countries ?? [] };
}

function useBulk(rows: SkuRow[], typed: Record<string, string>, reason: string, toast: ReturnType<typeof useToast>,
  done: () => void, t: Tr) {
  const [results, setResults] = useState<Record<string, BulkRowResult>>({});
  const [summary, setSummary] = useState<string | null>(null);
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const items = bulkItems(rows, typed);
  const run = async (dryRun: boolean) => {
    setBusy(true);
    try {
      const res = await apiSend<BulkResult>(`${CW_API}/skus`, { body: { items, reason: reason.trim(), dry_run: dryRun } });
      setResults(Object.fromEntries(res.rows.map((r) => [r.tour_id, r])));
      const set = res.summary.set ?? 0;
      const refused = res.rows.length - set - (res.summary.unchanged ?? 0);
      if (dryRun) {
        setSummary(t("result", set, refused));
        setChecked(set > 0);
      } else {
        toast.success(t("applied", res.written ?? 0), 4000);
        setSummary(null);
        setChecked(false);
        done();
      }
    } catch (e) {
      toast.error((e as Error).message, 6000);
    } finally {
      setBusy(false);
    }
  };
  const reset = () => { setChecked(false); setSummary(null); };
  return { items, results, summary, checked, busy, run, reset };
}

function BulkBar({ count, reason, setReason, bulk, t }: {
  count: number; reason: string; setReason: (r: string) => void; bulk: ReturnType<typeof useBulk>; t: Tr;
}) {
  const rule = useReasonRule();
  const ok = count > 0 && rule.ok(reason) && !bulk.busy;
  return (
    <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center", margin: `${SPACE.md} 0` }}
      data-testid="sku-bulk">
      <span style={{ fontWeight: 600, fontSize: TYPE.small }}>{t("typedCount", count)}</span>
      <Input size="sm" value={reason} maxLength={500} aria-label={t("bulkReason")} placeholder={`${t("bulkReason")} (${rule.range})`}
        onChange={(e) => { setReason(e.target.value); bulk.reset(); }} style={{ minWidth: 240 }} />
      <Button size="sm" variant="secondary" disabled={!ok} onClick={() => void bulk.run(true)}>{t("dryRun")}</Button>
      <Button size="sm" variant="primary" disabled={!ok || !bulk.checked} onClick={() => void bulk.run(false)}>
        {t("apply")}</Button>
      {bulk.summary && <span role="status" style={{ fontSize: TYPE.small }}>{bulk.summary}</span>}
    </div>
  );
}

function Head({ tab, onTab, data, t }: { tab: string; onTab: (v: string) => void; data: SkuReport | undefined; t: Tr }) {
  const n = useT(NEW_FORMAT_MSG);
  const newFormat = tab === NEW_FORMAT;
  return (
    <>
      <PageHeader breadcrumbs={[{ label: t("back"), href: CW_PAGE }]} title={t("listTitle")}
        description={newFormat ? n("description") : t("listDescription")} />
      {!newFormat && <Kpis data={data} t={t} />}
      <Tabs active={tab} onChange={onTab} variant="underline" ariaLabel={t("listTitle")} testId="sku-views"
        tabs={[...SKU_VIEWS.map((v) => ({ key: v, label: t(VIEW_LABEL[v]) })), { key: NEW_FORMAT, label: n("tab") }]} />
    </>
  );
}

function TourSkus() {
  const t = useT(SKU_MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const writer = useCanWrite("content.write");   // and not a read-only session (AA-1215)
  const [filters, setFilters] = useState<Filters>({ view: "missing", country: "", q: "" });
  const [newFormat, setNewFormat] = useState(false);   // its own list and API; what was typed here stays
  const [page, setPage] = useState({ index: 0, size: 50 });
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [reason, setReason] = useState(t("bulkReasonDefault"));
  const d = useSkuData(filters, page);
  const rows = d.report.data?.items ?? [];
  const refresh = useCallback(() => {
    setTyped({});
    void qc.invalidateQueries({ queryKey: ["tour-skus"] });
  }, [qc]);
  const bulk = useBulk(rows, typed, reason, toast, refresh, t);
  const onType = useCallback((id: string, v: string) => {
    setTyped((old) => ({ ...old, [id]: v }));
    bulk.reset();
  }, [bulk]);
  const columns = useColumns(typed, onType, writer, bulk.results, t);
  const setFilter = (f: Partial<Filters>) => {
    setFilters((old) => ({ ...old, ...f }));
    setPage((p) => ({ ...p, index: 0 }));
    bulk.reset();
  };
  const onTab = (v: string) => {
    setNewFormat(v === NEW_FORMAT);
    if (v !== NEW_FORMAT) setFilter({ view: v as SkuView });
  };
  return (
    <PageFrame>
      <Head tab={newFormat ? NEW_FORMAT : filters.view} onTab={onTab} data={d.report.data} t={t} />
      {newFormat ? <NewFormat /> : <>
      {writer && <BulkBar count={bulk.items.length} reason={reason} setReason={setReason} bulk={bulk} t={t} />}
      <DataTable<SkuRow>
        tableId="content-workspace-skus" data={rows} columns={columns} getRowId={(r) => r.tour_id}
        loading={d.report.isLoading} onRetry={refresh} error={listError(d.report, t("loadError"))} emptyTitle={t("empty")}
        emptyDescription={t("emptyDesc")} tableMinWidth={900}
        serverPagination={{ pageIndex: page.index, pageSize: page.size, total: d.report.data?.total ?? 0,
          onChange: (index, size) => setPage({ index, size }) }}
        toolbarExtra={<FilterControls filters={filters} onChange={setFilter} countries={d.countries} t={t} />}
      />
      </>}
    </PageFrame>
  );
}
