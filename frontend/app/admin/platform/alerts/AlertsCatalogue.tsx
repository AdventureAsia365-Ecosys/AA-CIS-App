"use client";
// app/admin/platform/alerts/AlertsCatalogue.tsx — Platform › Alerts › On call (AA-1311, over the catalogue of AA-1171).
//
// Written for the person who was just paged, top to bottom: what fires now (OnCall.tsx: since when, what it means, what
// to do, the runbook, who gets it), then every alert condition of the platform as a compact table with counted chips,
// search and filters in the URL (AlertsTable.tsx; a row opens AlertDetails.tsx), then the sources and the known gaps.
//
// API (backend GET /admin/platform/alerts/catalogue, api/routers/admin_alerts_catalogue.py, ops.read; BFF
// /api/admin/platform/*, admin only — lib/rbac.ts). AWS reads are cached 5 minutes on the server. The recipients come
// from GET /admin/platform/alert-recipients (same capability); without them the cards name the channel only.
// Pure helpers: lib/alertsCatalogue.ts. Kit only; no issue ids in the UI.

import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import {
  Button, ErrorState, K, PageHeader, Section, TableSkeleton, apiGet, useFormat, useT, useUrlFilters, SPACE, TYPE,
} from "../../../_kit";
import { CATALOGUE_PATH, SOURCES, type CatalogueResp } from "@/lib/alertsCatalogue";
import type { AlertRecipientsPage } from "@/lib/alertRecipients";
import AlertDetails from "./AlertDetails";
import AlertsTable from "./AlertsTable";
import OnCall from "./OnCall";
import { CATALOGUE } from "./catalogue.messages";
import { small } from "./parts";

const KEY = ["platform-alerts-catalogue"];
const RECIPIENTS_KEY = ["platform-alert-recipients"]; // the Recipients tab's own key: one read for both tabs

function Sources({ data }: { data: CatalogueResp }) {
  const t = useT(CATALOGUE);
  const { formatDateTime } = useFormat();
  return (
    <Section title={t("sourcesTitle")} testId="alerts-sources">
      <ul style={{ margin: 0, paddingLeft: SPACE.lg, display: "grid", gap: SPACE.xs }}>
        {SOURCES.map((s) => {
          const f = data.freshness[s];
          if (!f) return null;
          return (
            <li key={s} style={small}>
              <strong style={{ color: K.ink }}>{t(`source_${s}` as "source_aws")}</strong>{": "}
              {f.status === "ok" || f.status === "partial"
                ? t("sourceOk", f.as_of ? formatDateTime(f.as_of) : "—")
                : t("sourceDown", String(f.reason ?? f.status ?? "unknown"))}
            </li>
          );
        })}
      </ul>
      <p style={{ ...small, margin: `${SPACE.sm} 0 0` }}>{t("thresholdHow")}</p>
    </Section>
  );
}

function Loaded({ data }: { data: CatalogueResp }) {
  const t = useT(CATALOGUE);
  const { get, set } = useUrlFilters();
  const recipients = useQuery({
    queryKey: RECIPIENTS_KEY, queryFn: () => apiGet<AlertRecipientsPage>("/api/admin/platform/alert-recipients"),
    staleTime: 30_000,
  });
  const open = data.rows.find((r) => r.id === get("alert")) ?? null;
  const show = (id: string) => set("alert", id);
  return (
    <>
      <span data-testid="alerts-catalogue-ready" hidden />
      <OnCall data={data} receivers={recipients.data} onDetails={show} />
      <AlertsTable rows={data.rows} onOpen={show} />
      <Sources data={data} />
      <Section title={t("gapsTitle")} description={t("gapsNote")} testId="alerts-gaps">
        <ul style={{ margin: 0, paddingLeft: SPACE.lg, display: "grid", gap: SPACE.xs }}>
          {data.gaps.map((g) => <li key={g.key} style={{ fontSize: TYPE.small, color: K.ink, lineHeight: 1.5 }}>
            {g.text}</li>)}
        </ul>
      </Section>
      <AlertDetails row={open} receivers={recipients.data} onClose={() => set("alert", null)} />
    </>
  );
}

export default function AlertsCatalogue() {
  const t = useT(CATALOGUE);
  const q = useQuery({ queryKey: KEY, queryFn: () => apiGet<CatalogueResp>(CATALOGUE_PATH), staleTime: 60_000 });
  return (
    // The page (page.tsx) renders the one PageFrame and the tab strip above this header.
    <>
      <PageHeader
        title={t("title")}
        description={t("intro")}
        actions={<Button size="sm" variant="secondary" onClick={() => void q.refetch()} disabled={q.isFetching}>
          <RefreshCw size={13} /> {t("refresh")}</Button>}
      />
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.lg }}>
        {q.error && <ErrorState message={`${t("loadError")} ${(q.error as Error).message}`}
          onRetry={() => void q.refetch()} />}
        {!q.data && !q.error && <TableSkeleton rows={8} cols={6} />}
        {q.data && <Loaded data={q.data} />}
      </div>
    </>
  );
}
