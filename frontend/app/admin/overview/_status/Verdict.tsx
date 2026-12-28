"use client";
// app/admin/overview/_status/Verdict.tsx — AA-1140: the one verdict at the top ("All systems normal" / "N things need
// you" / a neutral partial line when a core source did not answer / unknown when the main sources did not answer) and the Needs attention list with its severity / status
// filters, sort and the resolved items of the range. The verdict and its rows come from the API (ops_status/verdict.py).

import { useState } from "react";
import { PageLink } from "../../../_kit/PageLink";
import { Badge, K, LinkButton, Section, TONE, useFormat, type Tone, SPACE, TYPE } from "../../../_kit";
import { stripInternalRefs } from "@/lib/issueIds";
import {
  APP_LABEL, ITEM_STATES, SEVERITIES, countBy, filterAttention, levelTone, parseSort, severityRank, sortRows,
  verdictHeadline, verdictWithoutDrills, isDrillItem as isDrill, withSort, type AttentionItem, type Verdict as V, type View, type SetView,
} from "@/lib/opsStatus";
import { ChipFilter, ClampText, SortSelect, rowWrap, small, sortOptions, useST, type ST } from "./ui";
import { useWords, type StatusWords } from "./words";
import { AssistButton, AssistSignals } from "./Assist";
import { AssistReplays } from "./AssistReplays";
import { AckControls, AckLine, AckTrail } from "./Ack";
import type { AckRules, AckTrailRow } from "@/lib/opsStatus";

const SORT_DEFAULT = "severity:desc";

function headline(v: V, t: ST): { text: string; tone: Tone } {
  const h = verdictHeadline(v);
  const text = h.key === "needYou" ? t("needYou", v.open) : t(h.key);
  // AA-1141: items set aside (acked, snoozed, muted) are said next to the headline, never hidden
  const aside = v.set_aside ? ` · ${t("setAside", v.set_aside)}` : "";
  return { text: text + aside, tone: h.tone as Tone };
}

function stateLabel(s: string, t: ST): string {
  if (s === "open") return t("stOpen");
  if (s === "snoozed") return t("stSnoozed");
  return s === "muted" ? t("stMuted") : t("stAcked");
}

function gateText(gate: V["chips"]["deploy_gate"], t: ST): string {
  if (gate === "open") return t("gateOpen");
  return gate === "closed" ? t("gateClosed") : t("gateUnknown");
}

function sortValue(col: string) {
  return (i: AttentionItem): string | number | null => {
    if (col === "since") return i.since;
    if (col === "app") return APP_LABEL[i.app] ?? i.app;
    return severityRank(i.severity) * 10 + (i.status === "open" ? 1 : 0);
  };
}

/** The detail line: built from fields (EN / VI), or outside free text shown as written with its source named. */
function ItemDetail({ item, w }: { item: AttentionItem; w: StatusWords }) {
  if (item.detail_msg) return <span style={small}>{w.text(item.detail_msg, item.detail)}</span>;
  if (!item.detail) return null;
  return <ClampText text={item.detail} label={item.detail_source ? w.source(item.source) : null}
    testId={`status-att-${item.id}-detail`} />;
}

function ItemRow({ item, range, rules, canAck }: {
  item: AttentionItem; range: string; rules: AckRules | undefined; canAck: boolean;
}) {
  const t = useST();
  const w = useWords();
  const { formatDateTime } = useFormat();
  return (
    <div role="listitem" data-testid={`status-att-${item.id}`}
      style={{ display: "grid", gap: SPACE.xs, padding: `${SPACE.sm} ${SPACE.md}`, border: `1px solid ${K.line}`, borderRadius: 8,
        background: K.card, minWidth: 0 }}>
      <div style={rowWrap}>
        <Badge tone={levelTone(item.severity) as Tone}>{item.severity.toUpperCase()}</Badge>
        <Badge tone="neutral" dot={false}>{w.app(item.app)}</Badge>
        <span style={{ fontWeight: 600, color: K.ink, overflowWrap: "anywhere", minWidth: 0 }}
          data-testid={`status-att-${item.id}-title`}>{stripInternalRefs(w.text(item.msg, item.title))}</span>
        {item.status !== "open" && <Badge tone="info" dot={false}>{stateLabel(item.status, t)}</Badge>}
        <span style={{ marginLeft: "auto", ...rowWrap }}>
          <AckControls item={item} rules={rules} range={range} canAck={canAck} />
          <AssistButton itemId={item.id} title={w.text(item.msg, item.title)} range={range} />
        </span>
      </div>
      <ItemDetail item={item} w={w} />
      <AckLine item={item} />
      <div style={{ ...rowWrap, ...small }}>
        {item.since && <span>{t("since", formatDateTime(item.since))}</span>}
        {item.count > 1 && <span>{t("times", item.count)}</span>}
        {item.source && <span>· {t("sourceName", item.source)}</span>}
        {item.links.map((l) => (
          <PageLink key={l.href} href={l.href} style={{ color: K.accentDeep, fontWeight: 600 }}>{t("linkName", l.label)}</PageLink>
        ))}
      </div>
    </div>
  );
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

/** The items of the apps in view; a drill item only when drills are shown. */
function inScope(items: AttentionItem[], view: View, drills: boolean): AttentionItem[] {
  return items.filter((i) => (drills || !isDrill(i)) && filterAttention([i], { apps: view.apps, sev: [], st: [] }).length);
}

/** "N drill items hidden · Show drills" (or "Hide drills"); nothing when the verdict has no drill item. */
function DrillToggle({ count, shown, onToggle }: { count: number; shown: boolean; onToggle: () => void }) {
  const t = useST();
  if (count === 0) return null;
  return (
    <span style={{ ...rowWrap, ...small }} data-testid="status-drills">
      {!shown && t("drillsHidden", count)}
      <LinkButton size="sm" onClick={onToggle}>{shown ? t("hideDrills") : t("showDrills")}</LinkButton>
    </span>
  );
}

export function VerdictCard({ verdict, view, setView, rules, canAck = false, trail = [] }: {
  verdict: V; view: View; setView: SetView; rules?: AckRules; canAck?: boolean; trail?: AckTrailRow[];
}) {
  const t = useST();
  // AA-1220: a synthetic Dev drill (verdict item "drill-<id>") is a rehearsal, not a problem: out of the list and out
  // of the headline count until "Show drills"; the count says how many are hidden, so nothing disappears silently.
  const [drills, setDrills] = useState(false);
  const h = headline(drills ? verdict : verdictWithoutDrills(verdict), t);
  const scoped = inScope(verdict.attention, view, drills);
  const shown = filterAttention(scoped, view);
  const sort = parseSort(view.sort.att, SORT_DEFAULT);
  const rows = sortRows(shown, sortValue(sort.col), sort.dir);
  const sev = countBy(scoped, (i) => i.severity);
  const st = countBy(scoped, (i) => i.status);
  return (
    <Section testId="status-verdict" bodyStyle={{ display: "grid", gap: SPACE.md }}>
      <div style={{ ...rowWrap, justifyContent: "space-between" }}>
        <span data-testid="status-verdict-title" role="status" aria-live="polite" aria-atomic="true"
          style={{ fontSize: TYPE.h2, fontWeight: 700, color: TONE[h.tone].fg }}>{h.text}</span>
        <Chips v={verdict} t={t} />
      </div>
      {verdict.attention.length > 0 && (
        <>
          <div style={rowWrap}>
            <ChipFilter label={t("severity")} testId="status-sev" value={view.sev} onChange={(f) => setView((v) => ({ sev: f(v.sev) }))}
              options={SEVERITIES.map((s) => ({ value: s, label: s.toUpperCase(), count: sev[s] ?? 0 }))} />
            <ChipFilter label={t("status")} testId="status-st" value={view.st} onChange={(f) => setView((v) => ({ st: f(v.st) }))}
              options={ITEM_STATES.filter((s) => s === "open" || st[s]).map((s) => ({ value: s,
                label: stateLabel(s, t), count: st[s] ?? 0 }))} />
            <DrillToggle count={verdict.attention.filter(isDrill).length} shown={drills}
              onToggle={() => setDrills((d) => !d)} />
            <span style={{ marginLeft: "auto" }}>
              <SortSelect label={t("sortBy")} value={`${sort.col}:${sort.dir}`}
                onChange={(s) => setView((v) => ({ sort: withSort(v.sort, "att", s === SORT_DEFAULT ? "" : s) }))}
                options={sortOptions([{ col: "severity", label: t("sortSeverity") }, { col: "since",
                  label: t("sortSince") }, { col: "app", label: t("sortApp") }])} />
            </span>
          </div>
          <div role="list" style={{ display: "grid", gap: SPACE.sm }} data-testid="status-attention">
            {rows.map((i) => <ItemRow key={i.id} item={i} range={view.range} rules={rules} canAck={canAck} />)}
            {rows.length === 0 && <span style={small}>{t("noAttention")}</span>}
          </div>
        </>
      )}
      <AssistSignals attentionIds={verdict.attention.map((i) => i.id)} range={view.range} />
      <AssistReplays />
      {!canAck && verdict.attention.length > 0 && <span style={small}>{t("ackNoRights")}</span>}
      <Resolved items={verdict.resolved} />
      <AckTrail rows={trail} />
    </Section>
  );
}
