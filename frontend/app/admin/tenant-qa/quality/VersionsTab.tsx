"use client";
// app/admin/tenant-qa/quality/VersionsTab.tsx — the tenants' tour rewrites with their score, checks and escalations; the
// drawer (TourVersionDrawer) corrects a sentence of the tenant's unpublished copy (AA-802). AA-1309: its filters are the
// kit FilterBar, in the URL.

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import {
  Badge, DataTable, FilterBar, K, SPACE, apiGet, formatUsd, mono, useFormat, useT, useUrlFilters, type ColumnDef,
} from "../../../_kit";
import { QA_PAGE_SIZE, pageIndexOf, pagedQuery } from "@/lib/tenantQa";
import { useQaFilters } from "../_filters";
import { M } from "./messages";
import type { Paged, VersionRow } from "./shared";
import { useCqText } from "./useCqText";

export function VersionsTab() {
  const t = useT(M);
  const { get, setMany } = useUrlFilters();
  const { tenant } = useQaFilters();
  const { bindingLabel } = useCqText();
  const { formatDateTime } = useFormat();
  const qs = pagedQuery(get, { tenant: "tenant_id", q: "q" }).toString();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["cq-versions", qs],
    queryFn: () => apiGet<Paged<VersionRow>>(`/api/admin/content-quality/tour-versions?${qs}`, { admin: true }),
  });
  const columns = useMemo<ColumnDef<VersionRow, unknown>[]>(() => [
    { accessorKey: "created_at", header: t("colWritten"), cell: (c) => <span style={{ color: K.muted, whiteSpace: "nowrap" }}>{formatDateTime(c.row.original.created_at)}</span> },
    { accessorKey: "tenant_name", header: t("colTenant") },
    { accessorKey: "tour_name", header: t("colTour") },
    { accessorKey: "version_number", header: t("colVersion") },
    { accessorKey: "status", header: t("colStatus") },
    { accessorKey: "quality_score", header: t("colScore"), cell: (c) => <span style={{ fontFamily: mono }}>{c.row.original.quality_score ?? "—"}</span> },
    { accessorKey: "qa_status", header: t("colQa"), cell: (c) => <span>{c.row.original.qa_status ?? "—"}{c.row.original.qa_auto_passed ? t("qaAuto") : ""}</span> },
    { id: "judge_binding", accessorKey: "judge_binding", header: t("colSetBy"), enableSorting: false,
      cell: (c) => <span style={{ whiteSpace: "nowrap" }}>{bindingLabel(c.row.original.judge_binding)}</span> },
    { id: "brand_claims_flagged", accessorKey: "brand_claims_flagged", header: t("colBrandClaims"), enableSorting: false,
      cell: (c) => {
        const n = c.row.original.brand_claims_flagged;
        return n == null ? <span style={{ color: K.muted }}>—</span> : n === 0 ? <span style={{ color: K.muted }}>0</span>
          : <Badge tone="warning" dot={false}>{t("notInSource", n)}</Badge>;
      } },
    { accessorKey: "escalations", header: t("colEscalations") },
    { accessorKey: "cost_usd", header: t("colCost"), cell: (c) => <span style={{ fontFamily: mono }}>{formatUsd(c.row.original.cost_usd, { form: "unit" })}</span> },
  ], [t, bindingLabel, formatDateTime]);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md, minWidth: 0 }}>
      <FilterBar testId="cq-versions-filters" search={{ placeholder: t("searchTour") }} selects={[tenant]} />
      <DataTable<VersionRow>
        data={data?.data ?? []} columns={columns} tableId="admin-content-quality-versions" getRowId={(r) => r.id}
        loading={isLoading} error={error ? String(error) : null} onRetry={() => refetch()}
        serverPagination={{ pageIndex: pageIndexOf(get), pageSize: QA_PAGE_SIZE, total: data?.total ?? 0,
                            onChange: (i) => setMany({ page: i ? String(i + 1) : null }) }}
        pageSize={QA_PAGE_SIZE} pageSizeOptions={[QA_PAGE_SIZE]} enableCsv csvFilename="tour-rewrites" stickyHeader
        tableMinWidth={980} searchable={false} emptyTitle={t("versionsEmpty")}
        filtered={Boolean(get("tenant") || get("q"))} onClearFilters={() => setMany({ tenant: null, q: null })}
        onRowClick={(r) => setMany({ version: r.id, page: get("page") || null })}
      />
    </div>
  );
}
