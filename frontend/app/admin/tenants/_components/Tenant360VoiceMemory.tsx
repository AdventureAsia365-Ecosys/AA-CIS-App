"use client";
// app/admin/tenants/_components/Tenant360VoiceMemory.tsx — AA-921 WM-29: the Tenant 360 "Voice memory" card (app ADR
// 0010): the tenant's active / candidate writing rules, its masked voice examples per writer and channel, and its
// latest release per writer. S300: on the Brand & voice tab, under the voice summary section (Tenant360VoiceSummary),
// which shows the summaries themselves. GET /admin/writing-memory/tenants/{id}/voice (admin only, tenant.read;
// every read filters the tenant id). The tenant never sees this card's data (memory: tenant sees content only).

import Link from "next/link";
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Badge, DataTable, ErrorState, K, KpiTile, Spinner, apiGet, mono, useFormat, useT, SPACE, TYPE, space } from "../../../_kit";
import { WM_API, type VoiceMemory } from "@/lib/writingMemory";
import { VM } from "./voiceMemory.messages";

type ReleaseRow = VoiceMemory["releases"][number];

function H({ children }: { children: React.ReactNode }) {
  return <div style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em",
    color: K.muted, margin: `${SPACE.lg} 0 ${SPACE.sm}` }}>{children}</div>;
}

export function Tenant360VoiceMemory({ tenantId }: { tenantId: string }) {
  const t = useT(VM);
  const { formatDateTime } = useFormat();
  const q = useQuery({ queryKey: ["tenant360", tenantId, "voice"],
    queryFn: () => apiGet<VoiceMemory>(`${WM_API}/tenants/${tenantId}/voice`) });
  const cols = useMemo<ColumnDef<ReleaseRow, unknown>[]>(() => [
    { accessorKey: "writer", header: t("colWriter"),
      cell: (c) => <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{c.row.original.writer}</span> },
    { accessorKey: "release_no", header: t("colRelease"), cell: (c) => `#${c.row.original.release_no}` },
    { accessorKey: "status", header: t("colStatus"),
      cell: (c) => <Badge tone={c.row.original.status === "active" ? "success" : "neutral"} dot={false}>
        {c.row.original.status}</Badge> },
    { accessorKey: "content_class", header: t("colClass"),
      cell: (c) => <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{c.row.original.content_class}</span> },
    { accessorKey: "rules", header: t("colRules") },
    { accessorKey: "activated_at", header: t("colActivated"),
      cell: (c) => (c.row.original.activated_at ? formatDateTime(c.row.original.activated_at) : "—") },
  ], [t, formatDateTime]);

  const groups = useMemo(() => {
    const out = new Map<string, { pinned: number; candidate: number; never: number }>();
    for (const e of q.data?.exemplars ?? []) {
      const k = `${e.writer} · ${e.channel}`;
      const g = out.get(k) ?? { pinned: 0, candidate: 0, never: 0 };
      g[e.status] += e.n;
      out.set(k, g);
    }
    return [...out.entries()];
  }, [q.data]);

  return (
    <section style={{ minWidth: 0, marginTop: space(5) }} data-testid="tenant360-voice-memory">
      <H>{t("title")}</H>
      <div style={{ fontSize: TYPE.small, color: K.muted, marginBottom: SPACE.sm }}>{t("help")}</div>
      {q.isLoading ? (
        <div style={{ fontSize: TYPE.caption, color: K.muted, display: "flex", gap: SPACE.xs, alignItems: "center" }}>
          <Spinner size={12} /> {t("loading")}</div>
      ) : q.isError || !q.data ? (
        <ErrorState message={t("loadError", (q.error as Error)?.message ?? "")} onRetry={() => q.refetch()} />
      ) : (
        <div style={{ display: "grid", gap: SPACE.md }}>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: SPACE.sm }}>
            <KpiTile size="sm" label={t("activeRules")} value={q.data.totals.active_rules}
              hint={t("candidateRules", q.data.totals.candidate_rules)} />
            <KpiTile size="sm" label={t("summaries")} value={q.data.totals.summaries}
              hint={q.data.preference.enabled ? t("summaryReady") : t("summaryOff")} />
            <KpiTile size="sm" label={t("exemplars")} value={q.data.totals.exemplars} />
            <KpiTile size="sm" label={t("activeReleases")} value={q.data.totals.active_releases} />
          </div>
          <div>
            <div style={{ fontSize: TYPE.caption, fontWeight: 600, marginBottom: SPACE.xs }}>{t("examplesByChannel")}</div>
            {groups.length ? groups.map(([k, g]) => (
              <div key={k} style={{ fontSize: TYPE.caption, color: K.ink2, marginBottom: SPACE["2xs"] }}>
                <span style={{ fontFamily: mono }}>{k}</span>: {t("exampleCounts", g.pinned, g.candidate, g.never)}
              </div>
            )) : <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("noExamples")}</div>}
          </div>
          <DataTable tableId="tenant360-voice-releases" data={q.data.releases} columns={cols}
            getRowId={(r) => r.release_id} paginate={false} compact tableMinWidth={560}
            emptyTitle={t("noReleases")} />
          <Link href="/admin/lab/writing-memory" style={{ fontSize: TYPE.small, color: K.accentDeep }}>{t("openWritingMemory")}</Link>
        </div>
      )}
    </section>
  );
}
