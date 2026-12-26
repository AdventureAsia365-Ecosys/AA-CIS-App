"use client";
// app/admin/tenant-qa/slate/SlateDrawer.tsx — AA-1309: one proposal with every tour it comes from. The list carries the
// first tour name only, which keeps a page of it small; this reads the proposal by its id.

import { useQuery } from "@tanstack/react-query";
import { Drawer, ErrorState, K, SPACE, TYPE, useFormat, useT } from "../../../_kit";
import { fetchJson } from "../../_components/auditPanels";
import { SeedLine } from "../../_components/SeedLine";
import { useChannelLabel } from "../_filters";
import { DrawerSection, Muted } from "../quality/pieceParts";
import { SLATE_PAGE } from "./messages";
import { StateBadge, useScore, useTopic, type SlateProposal } from "./shared";

function Proposal({ row }: { row: SlateProposal }) {
  const t = useT(SLATE_PAGE);
  const channel = useChannelLabel();
  const score = useScore();
  const { formatDateTime } = useFormat();
  const tours = row.tour_names;
  const facts = [channel(row.channel), t(row.route_id ? "journeyHint" : "momentHint"),
    row.segment_count != null && t("moments", row.segment_count), formatDateTime(row.created_at)].filter(Boolean);
  return (
    <div data-testid="slate-proposal" style={{ fontSize: TYPE.small, color: K.body }}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center", marginBottom: SPACE.lg }}>
        <StateBadge state={row.state} /><span>{facts.join(" · ")}</span>
      </div>
      <DrawerSection title={t("tours", tours.length)}>
        {tours.length === 0 ? "—" : <ul style={{ margin: 0, paddingLeft: SPACE.lg }}>{tours.map((n) => <li key={n}>{n}</li>)}</ul>}
      </DrawerSection>
      <DrawerSection title={t("colSeed")}>
        {row.seed ? <SeedLine seed={row.seed} /> : "—"}
        <Muted>{t("seedNote")}</Muted>
      </DrawerSection>
      <DrawerSection title={t("colScore")}>{score(row.score)}<Muted>{t("scoreNote")}</Muted></DrawerSection>
    </div>
  );
}

export function SlateDrawer({ tenantId, subjectId, onClose }: { tenantId: string; subjectId: string; onClose: () => void }) {
  const t = useT(SLATE_PAGE);
  const topic = useTopic();
  const q = useQuery({
    queryKey: ["tenant-qa", "slate-proposal", tenantId, subjectId],
    queryFn: () => fetchJson<{ data: SlateProposal[] }>(`/api/admin/dashboard/slate?${new URLSearchParams({ tenant_id: tenantId, subject_id: subjectId })}`)
      .then((d) => d.data[0] ?? null),
  });
  return (
    <Drawer open onClose={onClose} title={q.data ? topic(q.data) : t("title")}>
      {q.isPending ? t("loading")
        : q.isError ? <ErrorState message={q.error.message} onRetry={() => { void q.refetch(); }} />
          : q.data ? <Proposal row={q.data} /> : t("noneInState")}
    </Drawer>
  );
}
