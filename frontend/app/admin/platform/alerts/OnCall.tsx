"use client";
// app/admin/platform/alerts/OnCall.tsx — AA-1311: what fires now, one card per alert, page severity first. Each card
// answers the on-call questions in order: what does it mean, since when, what do I do, where do I look, who else knows.
// Nothing firing says so only when every source answered; a missing source is said first, never hidden behind a green line.
import { useState } from "react";
import {
  Badge, Button, Callout, K, RADIUS, SPACE, TYPE, ageParts, mono, sans, useFormat, useT,
} from "../../../_kit";
import {
  firingRows, firingSince, meaning, nextStep, staleSources, type CatalogueResp, type CatalogueRow, type Receivers,
} from "@/lib/alertsCatalogue";
import { CATALOGUE } from "./catalogue.messages";
import { CauseLinks, GoLink, SeverityBadge, WhoGets, small } from "./parts";

function Since({ r, now }: { r: CatalogueRow; now: number }) {
  const t = useT(CATALOGUE);
  const { formatDateTime } = useFormat();
  const { at, exact } = firingSince(r);
  const age = ageParts(at, now);
  if (!at || !age) return <span style={small}>{t("startUnknown")}</span>;
  const span = t(`span_${age.unit}` as "span_min", age.n);
  return <span style={small}>{t(exact ? "firingFor" : "lastAlerted", span, formatDateTime(at))}</span>;
}

function Line({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ fontSize: TYPE.small, color: K.body, lineHeight: 1.5 }}>
      <span style={{ display: "block", fontSize: TYPE.caption, color: K.muted }}>{label}</span>
      {children}
    </div>
  );
}

function FiringCard({ r, receivers, now, onDetails }: {
  r: CatalogueRow; receivers: Receivers | undefined; now: number; onDetails: (id: string) => void;
}) {
  const t = useT(CATALOGUE);
  const todo = nextStep(r);
  return (
    <li data-testid="alert-firing" style={{
      display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0, padding: SPACE.lg, fontFamily: sans,
      background: K.card, border: `1px solid ${r.severity === "page" ? K.dangerBorder : K.line}`, borderRadius: RADIUS.lg,
    }}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center" }}>
        <SeverityBadge severity={r.severity} />
        <Badge tone="neutral" dot={false}>{r.app_label}</Badge>
        <Since r={r} now={now} />
      </div>
      <div>
        <h3 style={{ margin: 0, fontSize: TYPE.body, fontWeight: 600, color: K.ink, lineHeight: 1.4 }}>{meaning(r)}</h3>
        <span style={{ ...small, fontFamily: mono, overflowWrap: "anywhere" }}>{r.name}</span>
      </div>
      {todo && <Line label={t("next")}>{todo}</Line>}
      <Line label={t("whoGets")}><WhoGets r={r} receivers={receivers} /></Line>
      <div style={{ display: "flex", flexWrap: "wrap", columnGap: SPACE.lg, rowGap: SPACE.sm, alignItems: "center", marginTop: "auto" }}>
        <CauseLinks r={r} />
        <Button size="sm" variant="ghost" onClick={() => onDetails(r.id)}
          aria-label={`${t("details")}: ${r.name}`}>{t("details")}</Button>
      </div>
    </li>
  );
}

export default function OnCall({ data, receivers, onDetails }: {
  data: CatalogueResp; receivers: Receivers | undefined; onDetails: (id: string) => void;
}) {
  const t = useT(CATALOGUE);
  const { formatDateTime } = useFormat();
  // The age is as old as the page load: a clock read during render would differ between two renders of one state.
  const [now] = useState(() => Date.now());
  const firing = firingRows(data.rows);
  const missing = staleSources(data.freshness).map((s) => t(`source_${s}` as "source_aws")).join(", ");
  if (firing.length === 0) {
    return missing
      ? <Callout tone="warning" title={t("nothingKnown")} testId="alerts-incomplete">{t("missing", missing)}</Callout>
      : <Callout tone="success" title={t("nothingFiring")} testId="alerts-quiet">
        {t("nothingFiringNote", formatDateTime(data.as_of))}</Callout>;
  }
  return (
    <section data-testid="alerts-on-call" aria-labelledby="alerts-on-call-title"
      style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.md }}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.md, alignItems: "baseline", justifyContent: "space-between" }}>
        <h2 id="alerts-on-call-title" style={{ margin: 0, fontSize: TYPE.h3, fontWeight: 600, color: K.ink, fontFamily: sans }}>
          {t("firingTitle", firing.length)}</h2>
        <GoLink href="/admin/platform/alerts?tab=recipients">{t("changeRecipients")}</GoLink>
      </div>
      {missing && <Callout tone="warning" testId="alerts-incomplete">{t("missing", missing)}</Callout>}
      <ul style={{
        listStyle: "none", margin: 0, padding: 0, display: "grid", gap: SPACE.md,
        gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 340px), 1fr))",
      }}>
        {firing.map((r) => <FiringCard key={r.id} r={r} receivers={receivers} now={now} onDetails={onDetails} />)}
      </ul>
    </section>
  );
}
