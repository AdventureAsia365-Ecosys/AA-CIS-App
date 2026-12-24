"use client";
// app/admin/content-workspace/skus/NewFormat.tsx — AA-1482: the view New format of the Tour SKUs list. The newest dry
// run of the new SKUs: the tours a person must decide first (each with its reason), the proposed SKUs, the tours that
// already have one. Nothing here changes a SKU; "Run again" queues the dry run.
//
// API: GET / POST /api/admin/content-workspace/skus/proposal (services/content_workspace/sku_proposal.py). Loaded on
// open, on a filter change and on Reload: no polling.

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useMemo, useState } from "react";
import {
  Button, DataTable, Input, K, KpiTile, Select, apiGet, apiSend, useCanWrite, useT, useToast, type ColumnDef, SPACE,
  TYPE,
} from "../../../_kit";
import { CW_API, tourHref, type Options } from "@/lib/contentWorkspace";
import {
  PROPOSAL_API, PROPOSAL_REASONS, PROPOSAL_STATES, proposalFacts, proposalUrl, type Proposal, type ProposalFilters,
  type ProposalRow, type ProposalState,
} from "@/lib/tourSku";
import { NEW_FORMAT_MSG } from "./newFormat.messages";

type Tr = ReturnType<typeof useT<typeof NEW_FORMAT_MSG.en>>;

function Kpis({ data, t }: { data: Proposal | undefined; t: Tr }) {
  return (
    <div style={{ display: "grid", gap: SPACE.md, margin: `${SPACE.lg} 0`,
      gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 180px), 1fr))" }}>
      <KpiTile label={t("undecided")} value={data?.undecided} valueTone={data?.undecided ? "warning" : undefined} />
      <KpiTile label={t("proposed")} value={data?.proposed} />
      <KpiTile label={t("current")} value={data?.current} />
      <KpiTile label={t("formatLabel")} value={data ? t("format", data.pattern, data.year) : undefined} />
    </div>
  );
}

function RunBar({ at, onReload, t }: { at: string | null | undefined; onReload: () => void; t: Tr }) {
  const toast = useToast();
  const writer = useCanWrite("content.write");
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      const res = await apiSend<{ created: boolean }>(PROPOSAL_API, { body: {} });
      toast.success(t(res.created ? "queued" : "running"), 5000);
    } catch (e) {
      toast.error((e as Error).message, 6000);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center", marginBottom: SPACE.md }}
      data-testid="sku-proposal-bar">
      <span style={{ fontSize: TYPE.small, color: K.muted }}>
        {at ? t("lastRun", new Date(at).toLocaleString()) : t("never")}</span>
      <Button size="sm" variant="secondary" onClick={onReload}>{t("reload")}</Button>
      {writer && <Button size="sm" variant="secondary" disabled={busy} onClick={() => void run()}>{t("run")}</Button>}
    </div>
  );
}

function Filters({ filters, onChange, countries, t }: {
  filters: ProposalFilters; onChange: (f: Partial<ProposalFilters>) => void; countries: Options["countries"]; t: Tr;
}) {
  return (
    <span style={{ display: "inline-flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
      <Select value={filters.state} size="sm" aria-label={t("stateLabel")}
        options={PROPOSAL_STATES.map((s) => ({ value: s, label: t(s) }))}
        onChange={(e) => onChange({ state: e.target.value as ProposalState })} />
      {filters.state === "undecided" && <Select value={filters.reason} size="sm" aria-label={t("reasonLabel")}
        options={[{ value: "", label: t("allReasons") }, ...PROPOSAL_REASONS.map((r) => ({ value: r, label: t(r) }))]}
        onChange={(e) => onChange({ reason: e.target.value })} />}
      <Input value={filters.q} placeholder={t("search")} aria-label={t("search")} size="sm"
        onChange={(e) => onChange({ q: e.target.value })} />
      <Select value={filters.country} size="sm" aria-label={t("colCountry")}
        options={[{ value: "", label: t("allCountries") }, ...countries.map((c) => ({ value: c.iso2, label: c.name }))]}
        onChange={(e) => onChange({ country: e.target.value })} />
    </span>
  );
}

function useColumns(state: ProposalState, t: Tr) {
  return useMemo<ColumnDef<ProposalRow, unknown>[]>(() => {
    const answer: ColumnDef<ProposalRow, unknown> = state === "undecided"
      ? { accessorKey: "reason", header: t("colWhy"), cell: (c) => {
        const reason = c.row.original.reason;
        return reason ? t(reason) : "—";
      } }
      : { accessorKey: "proposed_sku", header: t("colNew"), cell: (c) => c.row.original.proposed_sku ?? "—" };
    return [
      { accessorKey: "name", header: t("colTour"), cell: (c) => (
        <Link href={tourHref(c.row.original.tour_id)} style={{ color: K.accentDeep, overflowWrap: "anywhere" }}>
          {c.row.original.name ?? c.row.original.tour_id}</Link>) },
      { accessorKey: "country", header: t("colCountry"), cell: (c) => c.row.original.country ?? "—" },
      { accessorKey: "current_sku", header: t("colNow"), cell: (c) => c.row.original.current_sku ?? "—" },
      answer,
      { id: "facts", header: t("colFacts"), cell: (c) => (
        <span style={{ overflowWrap: "anywhere" }}>{proposalFacts(c.row.original.detail) || "—"}</span>) },
    ];
  }, [state, t]);
}

export function NewFormat() {
  const t = useT(NEW_FORMAT_MSG);
  const [filters, setFilters] = useState<ProposalFilters>({ state: "undecided", reason: "", country: "", q: "" });
  const [page, setPage] = useState({ index: 0, size: 50 });
  const options = useQuery({ queryKey: ["content-workspace-options"], retry: false,
    queryFn: () => apiGet<Options>(`${CW_API}/options`) });
  const url = proposalUrl({ ...filters, limit: page.size, offset: page.index * page.size });
  const list = useQuery({ queryKey: ["tour-sku-proposal", url], queryFn: () => apiGet<Proposal>(url),
    placeholderData: keepPreviousData, retry: false });
  const columns = useColumns(filters.state, t);
  const reload = () => void list.refetch();
  const setFilter = (f: Partial<ProposalFilters>) => {
    setFilters((old) => ({ ...old, ...f }));
    setPage((p) => ({ ...p, index: 0 }));
  };
  return (
    <>
      <Kpis data={list.data} t={t} />
      <RunBar at={list.data?.computed_at} onReload={reload} t={t} />
      <DataTable<ProposalRow>
        tableId="content-workspace-sku-proposal" data={list.data?.items ?? []} columns={columns}
        getRowId={(r) => r.tour_id} loading={list.isLoading} onRetry={reload}
        error={list.isError ? ((list.error as Error)?.message || t("loadError")) : null} emptyTitle={t("empty")}
        emptyDescription={t("emptyDesc")} tableMinWidth={900}
        serverPagination={{ pageIndex: page.index, pageSize: page.size, total: list.data?.total ?? 0,
          onChange: (index, size) => setPage({ index, size }) }}
        toolbarExtra={<Filters filters={filters} onChange={setFilter} countries={options.data?.countries ?? []} t={t} />}
      />
    </>
  );
}
