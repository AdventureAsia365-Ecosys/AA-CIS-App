"use client";
// app/admin/tenants/_components/Tenant360Audit.tsx — the Audit tab of Tenant 360 (moved from TenantDetail.tsx, AA-1308).

import { useQuery } from "@tanstack/react-query";
import { K, SPACE, TYPE, mono, useFormat, useT } from "../../../_kit";
import { TEN } from "../messages";
import { PanelError, PanelLoading } from "./PanelState";

// AA-666 — Audit: this tenant's action timeline, from GET /admin/tenants/{id}/audit (new endpoint).
export function TenantAudit({ tenantId }: { tenantId: string }) {
  const t = useT(TEN);
  const { formatDateTime } = useFormat();
  const q = useQuery({
    queryKey: ["tenant-audit", tenantId],
    staleTime: 0,   // a change made on another tab a moment ago is in the list
    queryFn: async () => {
      const res = await fetch(`/api/admin/tenants/${tenantId}/audit?limit=100`);
      if (!res.ok) throw new Error(String(res.status));
      return ((await res.json()).events ?? []) as { action: string; actor: string; created_at: string }[];
    },
  });
  if (q.isPending) return <PanelLoading label={t("loadingAudit")} cols={3} />;
  if (q.isError) return <PanelError message={t("auditLoadError")} onRetry={() => q.refetch()} />;
  const rows = q.data;
  if (rows.length === 0) return <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("noAudit")}</div>;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"] }}>
      {rows.map((e, i) => (
        <div key={i} style={{ display: "flex", gap: SPACE.md, padding: `${SPACE.xs} 0`, borderBottom: `1px solid ${K.line2}`, fontSize: TYPE.caption }}>
          <span style={{ color: K.muted2, fontFamily: mono, whiteSpace: "nowrap" }}>{formatDateTime(e.created_at)}</span>
          <span style={{ fontWeight: 600, color: K.ink }}>{e.action}</span>
          <span style={{ color: K.muted, marginLeft: "auto", fontFamily: mono, fontSize: TYPE.caption }}>{e.actor}</span>
        </div>
      ))}
    </div>
  );
}
