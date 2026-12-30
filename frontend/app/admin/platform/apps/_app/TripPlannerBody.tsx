"use client";
// app/admin/platform/apps/_app/TripPlannerBody.tsx — the TripPlanner part of an app's detail. It has no health endpoint:
// today's customer-facing LLM spend against its daily cap, and the per-stage caps (AA-1015).

import { Badge, K, RADIUS, SPACE, TYPE, useFormat, useT, type Tone } from "../../../../_kit";
import type { TpSpendToday, TripPlannerCard } from "@/lib/platform";
import { APPS } from "../messages";
import { TpStageCaps } from "../TpStageCaps";
import { noteStyle } from "./parts";

const LEVEL: Record<string, { tone: Tone; color: string; label: "levelOk" | "levelWarn" | "levelCap" }> = {
  ok: { tone: "success", color: K.success, label: "levelOk" },
  warn: { tone: "warning", color: K.amber, label: "levelWarn" },
  cap_reached: { tone: "danger", color: K.danger, label: "levelCap" },
};

function SpendBar({ pct, color, label }: { pct: number | null; color: string; label: string }) {
  const w = Math.max(0, Math.min(100, pct ?? 0));
  return (
    <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={w} title={label}
      style={{ height: 8, borderRadius: RADIUS.pill, background: K.line2, overflow: "hidden" }}>
      <div style={{ width: `${w}%`, height: "100%", background: color, borderRadius: RADIUS.pill }} />
    </div>
  );
}

function Spend({ spend: s }: { spend: TpSpendToday }) {
  const t = useT(APPS);
  const { formatUsd } = useFormat();
  const level = LEVEL[s.level] ?? LEVEL.ok;
  return (
    <div data-testid="platform-tp-spend" style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: SPACE.sm, flexWrap: "wrap" }}>
        <span style={{ fontSize: TYPE.small, color: K.muted }}>{t("spendToday")}</span>
        <span style={{ fontSize: TYPE.h3, fontWeight: 600 }}>{formatUsd(s.cost_usd)}</span>
        <span style={{ fontSize: TYPE.small, color: K.muted }}>{t("ofCap", formatUsd(s.cap_usd))}</span>
        <Badge tone={level.tone} dot={false}>{s.pct_of_cap == null ? "—" : `${s.pct_of_cap} %`}</Badge>
      </div>
      <SpendBar pct={s.pct_of_cap} color={level.color} label={t(level.label)} />
      <div style={noteStyle}>{t("callsSince", s.calls, s.since === "UTC midnight" ? t("utcMidnight") : s.since, s.stages.join(", "))}{" "}
        {s.cap_usd == null ? t("noProfileCap") : t("profileCap", formatUsd(s.cap_usd))}</div>
      <TpStageCaps spend={s} testId="platform-tp-stage-caps" />
    </div>
  );
}

/** AA-804: TripPlanner fails closed when its spend is unreadable (root ADR 0009), so AI is paused. */
function SpendUnread({ card }: { card: TripPlannerCard }) {
  const t = useT(APPS);
  const paused = card.ai?.paused !== false;
  return (
    <div data-testid="platform-tp-ai-paused" style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      {paused && <span><Badge tone="danger" dot={false}>{t("aiPaused")}</Badge></span>}
      <div style={{ ...noteStyle, color: K.danger }}>
        {t("spendUnreadable", card.error ?? "")} {paused ? t("aiPausedNote") : ""}
      </div>
    </div>
  );
}

export function TripPlannerBody({ card }: { card: TripPlannerCard }) {
  const t = useT(APPS);
  return (
    <>
      <div style={noteStyle}>{t("noHealthCheck")}</div>
      {card.spend_today ? <Spend spend={card.spend_today} /> : <SpendUnread card={card} />}
    </>
  );
}
