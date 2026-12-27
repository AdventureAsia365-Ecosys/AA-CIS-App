"use client";
// app/admin/cost-ops/IncidentCard.tsx — AA-665: a recorded cost incident (backend api/services/cost_incidents.py) shown
// on Cost Operations › DataForSEO when the window overlaps it. The text is the reviewed finding (trigger, scope,
// failure point, cause, what changed since); every number comes from the logs over the incident window, read live by
// GET /api/admin/dfs-usage/runs (field `incidents`). AA-994: labels in the UI language; the incident text stays as sent.

import type React from "react";
import { Badge, K, RADIUS, formatUsd, mono, useFormat, useT, SPACE, TYPE, Fact, FactList, KpiTile } from "../../_kit";
import { int, noteStyle, numStyle, statGrid } from "./costOpsUi";
import { PANELS } from "./panels.messages";

export interface IncidentView {
  id: string;
  provider: string;
  title: string;
  started_at: string;
  ended_at: string;
  trigger: string;
  scope: string;
  failure_point: string;
  cause: string;
  since_fixed: string[];
  investigated: string;
  dfs: {
    calls: number;
    live_calls: number;
    cost_usd: number;
    linked_calls: number;
    first_paid_at: string | null;
    last_paid_at: string | null;
    endpoints: { endpoint: string; calls: number; live_calls: number; cost_usd: number; keywords: number }[];
  };
  llm: {
    source: "raw" | "daily" | null;
    calls: number;
    cost_usd: number;
    stages: { stage: string; calls: number; cost_usd: number }[];
  };
}

const cardStyle: React.CSSProperties = {
  border: `1px solid ${K.dangerBorder}`, background: K.dangerTint, borderRadius: RADIUS.md, padding: `${SPACE.md} ${SPACE.md}`,
  marginBottom: SPACE.md, minWidth: 0,
};

export default function IncidentCard({ incident }: { incident: IncidentView }) {
  const t = useT(PANELS);
  const { formatDateTime } = useFormat();
  const { dfs, llm } = incident;
  const llmSub = llm.source === "daily"
    ? t("wholeDays")
    : llm.stages.map((s) => s.stage).join(", ");
  return (
    <section style={cardStyle} data-testid="cost-ops-incident" aria-label={t("incidentAria", incident.title)}>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm }}>
        <Badge tone="danger">{t("recordedIncident")}</Badge>
        <strong style={{ fontSize: TYPE.body, color: K.ink }}>{incident.title}</strong>
      </div>
      <div style={{ ...noteStyle, marginTop: SPACE.xs }}>
        {formatDateTime(incident.started_at)} → {formatDateTime(incident.ended_at)}
      </div>
      <div style={{ ...statGrid, marginTop: SPACE.sm }}>
        <KpiTile size="sm" label={t("dfsSpend")} value={formatUsd(dfs.cost_usd, { form: "whole" })} valueTone="danger"
              hint={t("callsLive", int(dfs.calls), int(dfs.live_calls))} />
        <KpiTile size="sm" label={t("llmSameRun")} value={formatUsd(llm.cost_usd, { form: "whole" })} hint={t("callsWith", int(llm.calls), llmSub)} />
        <KpiTile size="sm" label={t("firstPaid")} value={dfs.first_paid_at ? formatDateTime(dfs.first_paid_at) : "—"} />
        <KpiTile size="sm" label={t("lastPaid")} value={dfs.last_paid_at ? formatDateTime(dfs.last_paid_at) : "—"}
              hint={t("whereStopped")} />
      </div>
      {dfs.endpoints.length > 0 && (
        <div style={{ ...noteStyle, marginTop: SPACE.xs }}>
          {dfs.endpoints.filter((e) => e.calls > 0).map((e) => (
            <span key={e.endpoint} style={{ marginRight: SPACE.md, whiteSpace: "nowrap" }}>
              <span style={{ fontFamily: mono }}>{e.endpoint}</span>{" "}
              <span style={numStyle}>{int(e.calls)} · {formatUsd(e.cost_usd)}</span>
            </span>
          ))}
        </div>
      )}
      <div style={{ marginTop: SPACE.md }}>
        <FactList>
          <Fact wide label={t("trigger")}>{incident.trigger}</Fact>
          <Fact wide label={t("scope")}>{incident.scope}</Fact>
          <Fact wide label={t("failurePoint")}>{incident.failure_point}</Fact>
          <Fact wide label={t("cause")}>{incident.cause}</Fact>
          {incident.since_fixed.length > 0 && (
            <Fact wide label={t("changedSince")}>
              <ul style={{ margin: `${SPACE["2xs"]} 0 0`, paddingLeft: SPACE.lg }}>
                {incident.since_fixed.map((f) => <li key={f}>{f}</li>)}
              </ul>
            </Fact>
          )}
        </FactList>
      </div>
      {incident.investigated && <div style={{ ...noteStyle, marginTop: SPACE.sm }}>{incident.investigated}</div>}
    </section>
  );
}
