"use client";
// app/admin/tenant-qa/compliance/page.tsx — AA-1039 R6 slice 2 (root ADR 0019 d20 / d21). Tenant content QA › Compliance:
// the rows of acp_shared.content_compliance_flag (CIS 360) from GET /admin/tenant-qa/compliance. Two kinds:
//   - subject_gate: a tenant piece with no Adventure Asia subject, or a booking link outside the AA catalogue (the
//     AA-subject gate at write and before publish). Held: the publish answers 409 with the sentence the tenant reads.
//     Staff may release the text the check read (FlagDrawer.tsx, admin only; 409 when the tenant changed the text since).
//   - tour_retired: a live post about a tour AA retired (WordPress: moved to draft after the notice period;
//     Facebook: the tenant is asked to edit, nothing is deleted).
// Admin only (lib/rbac.ts PAGE_RULES /admin/tenant-qa). Tenants never see this page (memory: tenant sees content only).
// AA-1309: state, kind and tenant live in the URL; a resolved flag's drawer says who resolved it, when and why.
// AA-1303: the drawer moves through the loaded rows in the API's order; a release opens the next one.
import { useQuery } from "@tanstack/react-query";
import { Suspense, useMemo, useState } from "react";
import {
  Badge, Button, DataTable, FilterBar, K, PageFrame, PageHeader, SPACE, TYPE, Tabs, apiGet, useFormat, useT,
  useToast, useUrlFilters, type ColumnDef,
} from "../../../_kit";
import { neighbours } from "@/lib/reviewKeys";
import SocialContentSubNav, { SocialContentSplit } from "../../_components/SocialContentSubNav";
import { useChannelLabel, useQaFilters } from "../_filters";
import { FlagDrawer } from "./FlagDrawer";
import { COMPLIANCE } from "./messages";
import { useOutcome, type FlagList, type FlagRow } from "./shared";

/** The page opens on what is still open: the count My work links here with. */
const DEFAULT_STATE = "open";

function useColumns(): ColumnDef<FlagRow, unknown>[] {
  const t = useT(COMPLIANCE);
  const outcome = useOutcome();
  const channel = useChannelLabel();
  const { formatDateTime } = useFormat();
  return useMemo(() => [
    { id: "tenant", header: t("colTenant"), accessorFn: (r) => r.tenant_name ?? "—" },
    { id: "kind", header: t("colKind"), accessorFn: (r) => r.kind, cell: ({ row: { original: r } }) => (
      <Badge tone={r.kind === "subject_gate" ? "warning" : "danger"}>
        {r.kind === "subject_gate" ? t("kindSubjectGate") : t("kindTourRetired")}
      </Badge>
    ) },
    { id: "piece", header: t("colPiece"), accessorFn: (r) => r.piece_title ?? "", cell: ({ row: { original: r } }) => (
      <div style={{ minWidth: 0 }}>
        <div>{r.piece_title || t("noTitle")}</div>
        <div style={{ fontSize: TYPE.caption, color: K.muted }}>{[r.channel && channel(r.channel), r.tour_name].filter(Boolean).join(" · ")}</div>
      </div>
    ) },
    { id: "what", header: t("colWhat"), accessorFn: (r) => outcome(r) },
    { id: "tenant_sees", header: t("colTenantSees"), accessorFn: (r) => r.tenant_message },
    { id: "created_at", header: t("colCreated"), accessorFn: (r) => (r.created_at ? Date.parse(r.created_at) : 0),
      sortDescFirst: true, cell: ({ row: { original: r } }) => (
        <span style={{ color: K.muted, whiteSpace: "nowrap" }}>{formatDateTime(r.created_at)}</span>
      ) },
  // outcome is a new function on each render but only reads the language
  // eslint-disable-next-line react-hooks/exhaustive-deps
  ], [t, channel, formatDateTime]);
}

function Flags({ state, list }: { state: string; list: FlagList }) {
  const t = useT(COMPLIANCE);
  const { get, setMany } = useUrlFilters();
  const columns = useColumns();
  const toast = useToast();
  const [open, setOpen] = useState<{ flag: FlagRow; notice?: string } | null>(null);
  const around = neighbours(list.data.map((r) => r.flag_id), open?.flag.flag_id ?? "");
  const rowOf = (id: string | null) => list.data.find((r) => r.flag_id === id);
  const move = (id: string | null) => {
    const flag = rowOf(id);
    return flag ? () => setOpen({ flag }) : null;
  };
  // the list as it was when Release was pressed: the refetch may already have dropped the released row
  const released = (done: FlagRow) => {
    const flag = rowOf(around.next);
    const notice = t("released", done.piece_title || t("noTitle"));
    setOpen(flag ? { flag, notice } : null);
    if (!flag) toast.success(notice);
  };
  const nothingOpen = state === DEFAULT_STATE;
  return (
    <div data-testid="admin-content-ready">
      <DataTable<FlagRow> tableId="tenant-qa-compliance" data={list.data} columns={columns} getRowId={(r) => r.flag_id}
        onRowClick={(flag) => setOpen({ flag })} searchable={false} paginate={false} compact
        emptyTitle={nothingOpen ? t("empty") : t("emptyResolved")} emptyDescription={nothingOpen ? t("emptyBody") : undefined}
        emptyAction={nothingOpen ? <Button variant="secondary" onClick={() => setMany({ state: "resolved" })}>{t("seeResolved")}</Button> : undefined}
        filtered={Boolean(get("kind") || get("tenant"))} noMatchTitle={t("noMatch")}
        onClearFilters={() => setMany({ kind: null, tenant: null })} />
      {open && (
        <FlagDrawer key={open.flag.flag_id} flag={open.flag} notice={open.notice}
          position={{ index: around.index, total: list.data.length }} onPrev={move(around.prev)} onNext={move(around.next)}
          onReleased={() => released(open.flag)} onClose={() => setOpen(null)} />
      )}
    </div>
  );
}

function StateTabs({ state, counts }: { state: string; counts: FlagList["open_counts"] | undefined }) {
  const t = useT(COMPLIANCE);
  const { setMany } = useUrlFilters();
  const tabs = [
    { key: "open", label: t("tabOpen"), count: counts && counts.subject_gate + counts.tour_retired },
    { key: "resolved", label: t("tabResolved") },
    { key: "all", label: t("tabAll") },
  ];
  return (
    <Tabs variant="underline" tabs={tabs} active={state} ariaLabel={t("stateLabel")}
      onChange={(k) => setMany({ state: k === DEFAULT_STATE ? null : k })} />
  );
}

function Compliance() {
  const t = useT(COMPLIANCE);
  const { get } = useUrlFilters();
  const { tenant } = useQaFilters();
  const state = ["resolved", "all"].includes(get("state")) ? get("state") : DEFAULT_STATE;
  const kind = {
    key: "kind", label: t("colKind"), allLabel: t("allKinds"),
    options: [{ value: "subject_gate", label: t("kindSubjectGate") }, { value: "tour_retired", label: t("kindTourRetired") }],
  };
  const query = new URLSearchParams({ state, limit: "200" });
  if (get("kind")) query.set("kind", get("kind"));
  if (get("tenant")) query.set("tenant_id", get("tenant"));
  const q = useQuery({
    queryKey: ["tenant-qa-compliance", query.toString()],
    queryFn: () => apiGet<FlagList>(`/api/admin/tenant-qa/compliance?${query}`),
  });
  return (
    <div style={{ flex: 1, minWidth: 0, width: "100%", maxWidth: "100%" }}>
      <StateTabs state={state} counts={q.data?.open_counts} />
      <div style={{ margin: `${SPACE.md} 0` }}><FilterBar testId="compliance-filters" selects={[tenant, kind]} /></div>
      {q.isPending ? <DataTable<FlagRow> tableId="tenant-qa-compliance" data={[]} columns={[]} getRowId={(r) => r.flag_id} loading searchable={false} />
        : !q.data ? (  // a failed refetch keeps the rows, and the drawer with a typed reason
          <div role="alert" data-testid="admin-content-ready" style={{ padding: SPACE.xl, textAlign: "center", color: K.danger }}>
            {String(q.error).includes("503") ? t("unavailable") : q.error?.message}
          </div>
        ) : <Flags state={state} list={q.data} />}
    </div>
  );
}

export default function TenantQaCompliancePage() {
  const t = useT(COMPLIANCE);
  return (
    <PageFrame>
      <PageHeader title={t("title")} description={t("description")} />
      <SocialContentSplit gap={16} stack>
        <SocialContentSubNav active="compliance" />
        {/* the filters read the URL: useSearchParams needs a Suspense boundary for `next build` */}
        <Suspense fallback={null}><Compliance /></Suspense>
      </SocialContentSplit>
    </PageFrame>
  );
}
