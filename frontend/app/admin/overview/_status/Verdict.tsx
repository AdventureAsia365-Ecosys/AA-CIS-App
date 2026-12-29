"use client";
// app/admin/overview/_status/Verdict.tsx — AA-1140: the one verdict at the top ("All systems normal" / "N things need
// you" / a neutral partial line when a core source did not answer / unknown when the main sources did not answer), the
// Needs attention list (Attention.tsx) and, closed, the resolved items and the ack trail of the range. The verdict and
// its rows come from the API (ops_status/verdict.py). AA-1300: sized for the Now tab, which fits one screen.

import { useState } from "react";
import { Badge, Section, TONE, useFormat, type Tone, SPACE, TYPE } from "../../../_kit";
import {
  verdictHeadline, verdictWithoutDrills, type AckRules, type AckTrailRow, type SetView, type Verdict as V, type View,
} from "@/lib/opsStatus";
import { AckTrail } from "./Ack";
import { AssistSignals } from "./Assist";
import { Attention } from "./Attention";
import { rowWrap, small, useST, type ST } from "./ui";
import { useWords } from "./words";

function headline(v: V, t: ST): { text: string; tone: Tone } {
  const h = verdictHeadline(v);
  const text = h.key === "needYou" ? t("needYou", v.open) : t(h.key);
  // AA-1141: items set aside (acked, snoozed, muted) are said next to the headline, never hidden
  const aside = v.set_aside ? ` · ${t("setAside", v.set_aside)}` : "";
  return { text: text + aside, tone: h.tone as Tone };
}

function gateText(gate: string | null, t: ST): string {
  if (gate === "open") return t("gateOpen");
  return gate === "closed" ? t("gateClosed") : t("gateUnknown");
}

function Resolved({ items }: { items: V["resolved"] }) {
  const t = useST();
  const w = useWords();
  const { formatDateTime } = useFormat();
  if (items.length === 0) return null;
  return (
    <details data-testid="status-resolved">
      <summary style={{ ...small, cursor: "pointer" }}>{t("resolved", items.length)}</summary>
      <ul style={{ margin: `${SPACE.xs} 0 0`, paddingLeft: SPACE.lg, ...small }}>
        {items.map((r) => (
          <li key={r.id}>{w.text(r.msg, r.text)} · {formatDateTime(r.t)} – {formatDateTime(r.t2)}</li>
        ))}
      </ul>
    </details>
  );
}

function Chips({ v, t }: { v: V; t: ST }) {
  const gateTone: Tone = v.chips.deploy_gate === "open" ? "success" : "neutral";
  return (
    <div style={rowWrap} data-testid="status-chips">
      <Badge tone={v.chips.alarms_firing ? "danger" : "neutral"}>{t("alarmsFiring", v.chips.alarms_firing)}</Badge>
      <Badge tone={v.chips.open_alerts ? "warning" : "neutral"}>{t("openAlerts", v.chips.open_alerts)}</Badge>
      <Badge tone={v.chips.deploy_gate === "closed" ? "warning" : gateTone}>{gateText(v.chips.deploy_gate, t)}</Badge>
      {v.unknown.length > 0 && <span style={small}>{t("unknownSources", v.unknown.join(", "))}</span>}
    </div>
  );
}

export function VerdictCard({ verdict, view, setView, rules, canAck = false, trail = [], limit }: {
  verdict: V; view: View; setView: SetView; rules?: AckRules; canAck?: boolean; trail?: AckTrailRow[];
  /** Attention rows listed before "Show all" (thresholds.status_now_items); absent in an older API's answer. */
  limit?: number | null;
}) {
  const t = useST();
  // AA-1220: a synthetic Dev drill (verdict item "drill-<id>") is a rehearsal, not a problem: out of the list and out
  // of the headline count until "Show drills"; the count says how many are hidden, so nothing disappears silently.
  const [drills, setDrills] = useState(false);
  const h = headline(drills ? verdict : verdictWithoutDrills(verdict), t);
  return (
    <Section testId="status-verdict" bodyStyle={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.sm,
      padding: `${SPACE.md} ${SPACE.lg}` }}>
      <div style={{ ...rowWrap, justifyContent: "space-between" }}>
        <span data-testid="status-verdict-title" role="status" aria-live="polite" aria-atomic="true"
          style={{ fontSize: TYPE.h2, fontWeight: 700, color: TONE[h.tone].fg }}>{h.text}</span>
        <Chips v={verdict} t={t} />
      </div>
      {verdict.attention.length > 0 && (
        <Attention items={verdict.attention} limit={limit} view={view} setView={setView} rules={rules} canAck={canAck}
          drills={drills} onDrills={() => setDrills((d) => !d)} />)}
      <div style={{ ...rowWrap, alignItems: "flex-start", columnGap: SPACE.lg }}>
        <AssistSignals attentionIds={verdict.attention.map((i) => i.id)} range={view.range} />
        <Resolved items={verdict.resolved} />
        <AckTrail rows={trail} />
      </div>
    </Section>
  );
}
