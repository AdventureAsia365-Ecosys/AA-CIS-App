"use client";
// app/admin/review/WorkspaceHeader.tsx
// AA-1376 (S305 UX rework) — the sticky header of the Review Queue workspace: back to the queue, the tour name,
// country and version, which text is shown (the person's saved draft or the AI text), the progress ("2 days to fix ·
// 3 findings") with the count per severity, the finding navigation (previous / next, J / K) and the section tabs. On a
// phone it scrolls away with the page (the bottom bar stays), so the text keeps most of the screen.

import { ArrowLeft, ChevronDown, ChevronUp } from "lucide-react";
import {
  Badge, Button, IconButton, K, NEG_HAIRLINE, PageFrameHeader, PageHeader, SPACE, StatusBadge, TYPE, Tabs, negSpace, useIsPhone, useT,
} from "../../_kit";
import { D } from "./days.messages";
import { W } from "./workspace.messages";
import { SEV_TONE, useSevLabel } from "./DayEditor";
import type { ReviewWorkspace, Severity } from "@/lib/reviewDays";
import { progress, severityCounts } from "@/lib/reviewWorkspace";

export type WorkspaceTab = "days" | "fields" | "source";

export function WorkspaceHeader({
  ws, name, country, readOnly, navCount, activeIndex, onPrev, onNext, onBack, tab, onTab, dayFindings, fieldFindings,
}: {
  ws: ReviewWorkspace; name: string; country: string | null; readOnly: boolean; navCount: number;
  activeIndex: number; onPrev: () => void; onNext: () => void; onBack: () => void;
  tab: WorkspaceTab; onTab: (t: WorkspaceTab) => void; dayFindings: number; fieldFindings: number;
}) {
  const t = useT(W);
  const td = useT(D);
  const sev = useSevLabel();
  const phone = useIsPhone();
  const p = progress(ws);
  const counts = severityCounts(ws.findings);
  const meta = (
    <span style={{ display: "inline-flex", flexWrap: "wrap", alignItems: "center", gap: `${SPACE["2xs"]} ${SPACE.sm}` }}>
      {country && <span>{country}</span>}
      <span aria-hidden>·</span>
      <span>{t("version", ws.version.version_num)}</span>
      <Badge tone={ws.draft ? "accent" : "neutral"}>
        {ws.draft ? td("textFromDraft", ws.draft.version_num) : td("textFromVersion")}
      </Badge>
      {ws.review_status !== "pending" && <StatusBadge status={ws.review_status} />}
      {readOnly && <Badge tone="neutral">{t("readOnly")}</Badge>}
    </span>
  );
  const nav = (
    <div role="group" aria-label={t("keysHint")} title={t("keysHint")}
      style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
      <IconButton label={t("prevFinding")} title={`${t("prevFinding")} (K)`} disabled={navCount === 0} onClick={onPrev}>
        <ChevronUp size={14} />
      </IconButton>
      <span aria-live="polite" style={{ fontSize: TYPE.small, color: K.ink, minWidth: 110, textAlign: "center",
        fontVariantNumeric: "tabular-nums" }}>
        {navCount === 0 ? t("progressNone") : activeIndex >= 0 ? t("findingOf", activeIndex + 1, navCount) : t("findingCount", navCount)}
      </span>
      <IconButton label={t("nextFinding")} title={`${t("nextFinding")} (J)`} disabled={navCount === 0} onClick={onNext}>
        <ChevronDown size={14} />
      </IconButton>
    </div>
  );
  return (
    <PageFrameHeader sticky={!phone} style={{ paddingTop: SPACE.md, paddingBottom: 0 }}>
      <Button variant="ghost" size="sm" onClick={onBack} style={{ marginBottom: SPACE.xs, marginLeft: negSpace(2) }}>
        <ArrowLeft size={13} /> {t("backToQueue")}
      </Button>
      <PageHeader title={name} documentTitle={name} section={td("daysTitle")} description={meta} actions={nav} />
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: `${SPACE.xs} ${SPACE.sm}`,
        marginTop: negSpace(3), marginBottom: SPACE.sm, fontSize: TYPE.small, color: K.ink }}>
        <strong>{p.findings === 0 ? t("progressNone") : t("progress", p.days, p.findings)}</strong>
        {(["block", "confirm", "warning"] as Severity[]).filter((s) => counts[s] > 0).map((s) => (
          <Badge key={s} tone={SEV_TONE[s]} style={{ flexShrink: 0 }}>{`${sev(s)} · ${counts[s]}`}</Badge>
        ))}
      </div>
      <Tabs variant="underline" ariaLabel={t("tabsAria")} active={tab} onChange={(k) => onTab(k as WorkspaceTab)}
        style={{ marginBottom: NEG_HAIRLINE }}
        tabs={[
          { key: "days", label: t("tabDays"), count: dayFindings || undefined },
          { key: "fields", label: t("tabFields"), count: fieldFindings || undefined },
          { key: "source", label: t("tabSource") },
        ]} />
    </PageFrameHeader>
  );
}
