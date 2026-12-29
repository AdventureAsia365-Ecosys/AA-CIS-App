"use client";
// app/admin/platform/apps/_app/CrmJobs.tsx — AA-936: the CRM's job backlog per kind (GET /api/admin/platform/apps/crm/jobs
// -> the CRM's own jobs summary, asked with the staff member's own token; read once on open, never polled).

import { useQuery } from "@tanstack/react-query";
import { DataTable, K, SPACE, SkeletonBar, TYPE, apiGet, formatDuration, mono, useT, type ColumnDef } from "../../../../_kit";
import type { CrmJobKind, CrmJobsResp } from "@/lib/platform";
import { APPS } from "../messages";
import { APPS_PATH, noteStyle } from "./parts";

type T = ReturnType<typeof useT<typeof APPS.en>>;

const columns = (t: T): ColumnDef<CrmJobKind>[] => [
  { id: "kind", header: t("colKind"), accessorKey: "kind",
    cell: ({ row }) => <span style={{ fontFamily: mono, overflowWrap: "anywhere" }}>{row.original.kind}</span> },
  { id: "queued", header: t("colQueued"), accessorKey: "queued" },
  { id: "running", header: t("colRunning"), accessorKey: "running" },
  { id: "failed", header: t("colFailed"), accessorKey: "failed_24h",
    cell: ({ row }) => <span style={{ color: row.original.failed_24h > 0 ? K.danger : K.body }}>{row.original.failed_24h}</span> },
  { id: "oldest", header: t("colOldest"), accessorFn: (k) => k.oldest_queued_age_s ?? -1,
    cell: ({ row }) => {
      const age = row.original.oldest_queued_age_s;
      return <span style={{ whiteSpace: "nowrap" }}>{age == null ? "—" : formatDuration(age * 1000)}</span>;
    } },
];

function Jobs({ data }: { data: CrmJobsResp }) {
  const t = useT(APPS);
  if (data.status !== "ok") {
    return (
      <div style={noteStyle}>
        {data.reason === "cognito_session_required"
          ? t("crmSignIn")
          : t("crmNoAnswer", String(data.http_status ?? data.reason ?? data.status))}
      </div>
    );
  }
  if (data.kinds.length === 0) return <div style={noteStyle}>{t("noJobs")}</div>;
  return (
    <DataTable<CrmJobKind> tableId="platform-crm-jobs" data={data.kinds} columns={columns(t)} getRowId={(k) => k.kind}
      caption={t("crmJobs")} searchable={false} paginate={false} compact />
  );
}

export function CrmJobs() {
  const t = useT(APPS);
  const jobs = useQuery({
    queryKey: ["platform-apps", "crm-jobs"],
    queryFn: () => apiGet<CrmJobsResp>(`${APPS_PATH}/crm/jobs`),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
  return (
    <div data-testid="platform-app-crm-jobs" style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.xs }}>
      <h3 style={{ margin: 0, fontSize: TYPE.body, fontWeight: 600, color: K.ink }}>{t("crmJobs")}</h3>
      {jobs.isLoading && <SkeletonBar w="60%" />}
      {jobs.isError && <div style={noteStyle}>{t("crmJobsError")}</div>}
      {jobs.data && <Jobs data={jobs.data} />}
    </div>
  );
}
