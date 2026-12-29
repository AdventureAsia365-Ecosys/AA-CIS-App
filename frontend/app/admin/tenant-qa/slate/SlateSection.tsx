"use client";
// app/admin/tenant-qa/slate/SlateSection.tsx — a tenant's slate: the topics proposed to it per channel and what became
// of them (GET /admin/dashboard/slate). AA-1309: the server filters, sorts and pages; the list opens on what the tenant
// picked or used, the counts per state on top come from the database, and every filter is in the URL.

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import {
  DataTable, EmptyState, FilterBar, K, KpiTile, SPACE, TYPE, mono, useFormat, useT, useUrlFilters, type ColumnDef,
  type FilterSelect,
} from "../../../_kit";
import { keepWhileSorting } from "@/lib/keepWhileSorting";
import { QA_PAGE_SIZE, SLATE_STATES, pageIndexOf, slateQuery } from "@/lib/tenantQa";
import { fetchJson } from "../../_components/auditPanels";
import { useChannelLabel, useQaFilters } from "../_filters";
import { SeedCell } from "../quality/SeedCell";
import { useLookup } from "../quality/useCqText";
import { SlateDrawer } from "./SlateDrawer";
import { SLATE_PAGE, SLATE_STATE, SLATE_STATE_HINT } from "./messages";
import { StateBadge, useScore, useTopic, type SlatePage, type SlateRow } from "./shared";

/** Everything the list filters by, except the tenant and the state. */
const FILTERS = ["channel", "kind", "seed", "q"];
const oneLine: React.CSSProperties = { display: "block", minWidth: 0, maxWidth: 260, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" };

function useColumns(): ColumnDef<SlateRow, unknown>[] {
  const t = useT(SLATE_PAGE);
  const channel = useChannelLabel();
  const topic = useTopic();
  const score = useScore();
  const { formatDate } = useFormat();
  return useMemo(() => [
    { id: "topic", accessorFn: (r) => topic(r), header: t("colTopic"),
      cell: ({ row: { original: r } }) => <strong style={oneLine} title={topic(r)}>{topic(r)}</strong> },
    { id: "channel", accessorFn: (r) => channel(r.channel), header: t("colChannel") },
    { id: "state", accessorKey: "state", header: t("colState"), cell: ({ row: { original: r } }) => <StateBadge state={r.state} /> },
    { id: "tour", accessorKey: "tour_name", header: t("colTour"), enableSorting: false,
      cell: ({ row: { original: r } }) => (
        <span style={{ display: "flex", gap: SPACE.xs, minWidth: 0 }}>
          <span style={oneLine} title={r.tour_name}>{r.tour_name || "—"}</span>
          {r.tour_count > 1 && <span style={{ color: K.muted, whiteSpace: "nowrap" }}>{t("moreTours", r.tour_count - 1)}</span>}
        </span>
      ) },
    { id: "kind", accessorFn: (r) => t(r.route_id ? "journey" : "moment"), header: t("colKind"), enableSorting: false,
      cell: ({ row: { original: r } }) => <span style={{ whiteSpace: "nowrap" }} title={t(r.route_id ? "journeyHint" : "momentHint")}>{t(r.route_id ? "journey" : "moment")}</span> },
    { id: "seed", accessorFn: (r) => r.seed?.place ?? "", header: t("colSeed"), enableSorting: false,
      cell: ({ row: { original: r } }) => <SeedCell seed={r.seed} topic={topic(r)} /> },
    { id: "score", accessorKey: "score", header: t("colScore"), meta: { align: "right" }, sortDescFirst: true,
      cell: ({ row: { original: r } }) => <span style={{ fontFamily: mono }}>{score(r.score)}</span> },
    { id: "created", accessorKey: "created_at", header: t("colProposed"), sortDescFirst: true,
      cell: ({ row: { original: r } }) => <span style={{ color: K.muted, whiteSpace: "nowrap" }}>{formatDate(r.created_at)}</span> },
    // topic and score are new functions on each render but only read `t`
    // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [t, channel, formatDate]);
}

function useSelects(byChannel: FilterSelect, tenant: FilterSelect): FilterSelect[] {
  const t = useT(SLATE_PAGE);
  const state = useLookup(SLATE_STATE);
  return [
    { ...tenant, allLabel: t("chooseTenant") },
    // no value is the default view: what the tenant picked or used
    { key: "state", label: t("stateFilter"), allLabel: t("activeOnly"),
      options: [{ value: "all", label: t("allStates") }, ...SLATE_STATES.map((s) => ({ value: s, label: state(s) }))] },
    byChannel,
    { key: "kind", label: t("kindFilter"), allLabel: t("allKinds"),
      options: [{ value: "segment", label: t("moment") }, { value: "route", label: t("journey") }] },
    { key: "seed", label: t("seedFilter"), allLabel: t("anySeed"), options: [{ value: "mismatch", label: t("seedMismatch") }] },
  ];
}

function StateCounts({ counts }: { counts: SlatePage["by_state"] | undefined }) {
  const t = useT(SLATE_PAGE);
  const name = useLookup(SLATE_STATE);
  const hint = useLookup(SLATE_STATE_HINT);
  return (
    <div role="group" aria-label={t("counts")} data-testid="slate-counts"
      style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: SPACE.sm }}>
      {SLATE_STATES.map((s) => <KpiTile key={s} size="sm" label={name(s)} value={counts?.[s]} info={hint(s)} />)}
    </div>
  );
}

function SlateList({ tenant }: { tenant: string }) {
  const t = useT(SLATE_PAGE);
  const { get, setMany } = useUrlFilters();
  const query = slateQuery(get).toString();
  const q = useQuery({
    queryKey: ["tenant-qa", "slate", query],
    queryFn: () => fetchJson<SlatePage>(`/api/admin/dashboard/slate?${query}`),
    placeholderData: keepWhileSorting(query),
  });
  const columns = useColumns();
  const { data: rows = [], total = 0, by_state: counts } = q.data ?? {};
  const none = counts != null && SLATE_STATES.every((s) => !counts[s]);
  const filtered = FILTERS.some((k) => get(k));
  const subject = get("proposal");
  const keepPage = (patch: Record<string, string | null>) => setMany({ ...patch, page: get("page") || null });
  return (
    <>
      <StateCounts counts={counts} />
      <DataTable<SlateRow>
        tableId="tenant-qa-slate" data={rows} columns={columns} getRowId={(r) => r.subject_id}
        loading={q.isPending} error={q.error?.message ?? null} onRetry={() => { void q.refetch(); }}
        serverPagination={{ pageIndex: pageIndexOf(get), pageSize: QA_PAGE_SIZE, total,
                            onChange: (i) => setMany({ page: i ? String(i + 1) : null }) }}
        pageSize={QA_PAGE_SIZE} pageSizeOptions={[QA_PAGE_SIZE]} manualSorting
        sorting={get("sort") ? [{ id: get("sort"), desc: get("dir") === "desc" }] : []}
        onSortingChange={(next) => setMany({ sort: next[0]?.id ?? null, dir: next[0]?.desc ? "desc" : null })}
        searchable={false} compact stickyHeader maxBodyHeight="calc(100vh - 420px)" tableMinWidth={1040}
        emptyTitle={t("emptyTitle")} emptyDescription={t("emptyDescription")}
        // the default view hides the proposals nobody acted on: say so instead of "no proposals"
        filtered={filtered || !none} noMatchTitle={t("noneInState")} noMatchDescription={t("noneInStateBody")}
        onClearFilters={() => setMany({ ...Object.fromEntries(FILTERS.map((k) => [k, null])), state: "all" })}
        onRowClick={(r) => keepPage({ proposal: r.subject_id })}
      />
      {subject && <SlateDrawer key={subject} tenantId={tenant} subjectId={subject} onClose={() => keepPage({ proposal: null })} />}
    </>
  );
}

export function SlateSection() {
  const t = useT(SLATE_PAGE);
  const { get } = useUrlFilters();
  const filters = useQaFilters();
  const selects = useSelects(filters.channel, filters.tenant);
  const tenant = get("tenant");
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
      <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted, maxWidth: 760 }}>{t("about")}</p>
      <FilterBar testId="slate-filters" search={{ placeholder: t("search") }} selects={selects} />
      {tenant ? <SlateList tenant={tenant} /> : <EmptyState title={t("selectTenant")} description={t("selectTenantBody")} />}
    </div>
  );
}
