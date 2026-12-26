"use client";
// app/admin/tenant-qa/review-log/Escalations.tsx — the tour rewrites the automatic repairs could not clear
// (GET /admin/a4/review-log). AA-1309: checks by name, the tour by name, and a pending row links to where a person acts:
// the rewrite's drawer in Content quality, with its flagged sentences.

import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import {
  Badge, Callout, DataTable, Drawer, ErrorState, K, KitLink, SPACE, TYPE, useFormat, useT, useUrlFilters, type ColumnDef,
} from "../../../_kit";
import { fetchJson } from "../../_components/auditPanels";
import { countChecks, escalationHref, reviewLogQueries } from "@/lib/tenantQa";
import { TOUR_FIELD } from "../quality/messages";
import { useLookup } from "../quality/useCqText";
import { LOG, REVIEW_STATE } from "./messages";
import { LogSection, tokenBadge } from "./parts";
import { useCheckName } from "./useCheckName";

interface Finding { check_id: string; field: string | null; description: string | null; source_span: string | null }
interface Escalation {
  id: string; tenant_name: string | null; tour_name?: string | null; tenant_tour_version_id: string;
  failure_summary: string | null; escalate_detail: Finding[] | null; review_status: string; created_at: string | null;
}

const EMPTY: Escalation[] = [];
const PENDING = "pending";
/** The API's sentence "T3 QA failed after 2 repair attempt(s) — …" holds one thing the findings do not: the repairs. */
const REPAIRS = /failed after (\d+) repair/;

function CheckBadges({ items }: { items: Finding[] }) {
  const name = useCheckName();
  return (
    <span style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs, minWidth: 0 }}>
      {countChecks(items).map(([id, n]) => (
        <span key={id} title={id} style={{ minWidth: 0 }}>
          <Badge tone="neutral" style={tokenBadge}>{name(id)}{n > 1 ? ` ×${n}` : ""}</Badge>
        </span>
      ))}
    </span>
  );
}

function ActLink({ row }: { row: Escalation }) {
  const t = useT(LOG);
  if (row.review_status !== PENDING) return <span style={{ color: K.muted }}>{t("noAction")}</span>;
  return (
    <span onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
      <KitLink look="inline" href={escalationHref(row.tenant_tour_version_id)}>{t("correct")}</KitLink>
    </span>
  );
}

function useColumns(): ColumnDef<Escalation, unknown>[] {
  const t = useT(LOG);
  const state = useLookup(REVIEW_STATE);
  const { formatDateTime } = useFormat();
  return useMemo(() => [
    { id: "tenant", header: t("colTenant"), accessorFn: (r) => r.tenant_name ?? "—" },
    { id: "tour", header: t("colTour"), accessorFn: (r) => r.tour_name ?? "—" },
    { id: "checks", header: t("colChecks"), accessorFn: (r) => (r.escalate_detail ?? []).length,
      cell: ({ row: { original: r } }) => <CheckBadges items={r.escalate_detail ?? []} /> },
    { id: "status", header: t("colStatus"), accessorFn: (r) => state(r.review_status),
      cell: ({ row: { original: r } }) => <Badge tone={r.review_status === PENDING ? "warning" : "neutral"}>{state(r.review_status)}</Badge> },
    { id: "created_at", header: t("colCreated"), accessorFn: (r) => (r.created_at ? Date.parse(r.created_at) : 0), sortDescFirst: true,
      cell: ({ row: { original: r } }) => <span style={{ color: K.muted, whiteSpace: "nowrap" }}>{formatDateTime(r.created_at)}</span> },
    { id: "act", header: t("colAct"), enableSorting: false, cell: ({ row: { original: r } }) => <ActLink row={r} /> },
  ], [t, state, formatDateTime]);
}

function EscalationDetail({ row }: { row: Escalation }) {
  const t = useT(LOG);
  const name = useCheckName();
  const field = useLookup(TOUR_FIELD);
  const items = row.escalate_detail ?? [];
  const repairs = REPAIRS.exec(row.failure_summary ?? "");
  return (
    <div style={{ display: "grid", gap: SPACE.md, fontSize: TYPE.small, color: K.body }}>
      <div>{row.tour_name}</div>
      <div>{repairs ? t("afterRepairs", Number(repairs[1])) : row.failure_summary}</div>
      <ActLink row={row} />
      <strong>{t("foundCount", items.length)}</strong>
      {items.map((item, i) => (
        <div key={i} style={{ border: `1px solid ${K.line}`, borderRadius: 8, padding: SPACE.sm, overflowWrap: "anywhere" }}>
          <div title={item.check_id}><strong>{name(item.check_id)}</strong>{item.field && ` ${t("inSection", field(item.field))}`}</div>
          {item.description && !item.check_id.endsWith(`:${item.description}`) && <div style={{ fontSize: TYPE.caption }}>{item.description}</div>}
          {item.source_span && <div style={{ color: K.muted, marginTop: SPACE["2xs"] }}>“{item.source_span}”</div>}
        </div>
      ))}
    </div>
  );
}

function EscalationTable({ q, onOpen }: { q: UseQueryResult<Escalation[], Error>; onOpen: (row: Escalation) => void }) {
  const t = useT(LOG);
  const { get, setMany } = useUrlFilters();
  const columns = useColumns();
  if (q.isError) return <ErrorState message={q.error.message} onRetry={() => { void q.refetch(); }} />;
  return (
    // the UI smoke waits for this mark: only once the read answered
    <div data-testid={q.isPending ? undefined : "admin-content-ready"}>
      <DataTable<Escalation> tableId="a4-review-log" data={q.data ?? EMPTY} columns={columns} getRowId={(r) => r.id} loading={q.isPending}
        onRowClick={onOpen} searchable={false} pageSize={25} compact emptyTitle={t("noEscalations")}
        filtered={["tenant", "from", "to"].some((k) => get(k))} noMatchTitle={t("noEscalationsHere")}
        onClearFilters={() => setMany({ tenant: null, from: null, to: null })} />
    </div>
  );
}

export function Escalations() {
  const t = useT(LOG);
  const { get } = useUrlFilters();
  const [open, setOpen] = useState<Escalation | null>(null);
  const query = reviewLogQueries(get).escalations;
  const q = useQuery({
    queryKey: ["a4-review-log", query],
    queryFn: () => fetchJson<{ data: Escalation[] }>(`/api/admin/a4/review-log?${query}`).then((d) => d.data),
  });
  const all = (q.data ?? EMPTY).flatMap((r) => r.escalate_detail ?? []);
  return (
    <LogSection title={t("reviewTitle")} intro={t("reviewIntro")} testId="review-log-escalations">
      {get("channel") && <Callout tone="info" style={{ marginBottom: SPACE.md }}>{t("noChannelHere")}</Callout>}
      {all.length > 0 && <div style={{ marginBottom: SPACE.md }}><CheckBadges items={all} /></div>}
      <EscalationTable q={q} onOpen={setOpen} />
      <Drawer open={open != null} onClose={() => setOpen(null)} title={open?.tenant_name ?? "—"}>
        {open && <EscalationDetail row={open} />}
      </Drawer>
    </LogSection>
  );
}
