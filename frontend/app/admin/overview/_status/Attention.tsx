"use client";
// app/admin/overview/_status/Attention.tsx — AA-1300: the Needs attention rows of the Now tab. One line per item
// (severity, app, title, since, set aside / analyse), the rest of it under "Details"; the first rows are listed (as many
// as the setting cis.ops.status_now_items says, lib/opsStatusTabs.ts firstRows) and "Show all (n)" lists every one.
// The headline above counts ALL items, so a row that is not listed is never a hidden problem.

import { useState, type ReactNode } from "react";
import { PageLink } from "../../../_kit/PageLink";
import { Badge, K, LinkButton, useFormat, useIsPhone, type Tone, SPACE, TYPE } from "../../../_kit";
import { stripInternalRefs } from "@/lib/issueIds";
import {
  APP_LABEL, ITEM_STATES, SEVERITIES, countBy, filterAttention, isDrillItem as isDrill, levelTone, parseSort,
  severityRank, sortRows, withSort, type AckRules, type AttentionItem, type SetView, type View,
} from "@/lib/opsStatus";
import { firstRows } from "@/lib/opsStatusTabs";
import { AckControls, AckLine } from "./Ack";
import { AssistButton } from "./Assist";
import { ChipFilter, ClampText, SortSelect, rowWrap, small, sortOptions, useST, type ST } from "./ui";
import { useWords, type StatusWords } from "./words";

const SORT_DEFAULT = "severity:desc";

function stateLabel(s: string, t: ST): string {
  if (s === "open") return t("stOpen");
  if (s === "snoozed") return t("stSnoozed");
  return s === "muted" ? t("stMuted") : t("stAcked");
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

/** Everything about an item that is not on its line. */
function ItemMore({ item, w, canAck }: { item: AttentionItem; w: StatusWords; canAck: boolean }) {
  const t = useST();
  return (
    <div id={`status-att-${item.id}-more`} style={{ display: "grid", gap: SPACE.xs, minWidth: 0 }}>
      <ItemDetail item={item} w={w} />
      <AckLine item={item} />
      <div style={{ ...rowWrap, ...small }}>
        {item.count > 1 && <span>{t("times", item.count)}</span>}
        {item.source && <span>{t("sourceName", item.source)}</span>}
        {item.links.map((l) => (
          <PageLink key={l.href} href={l.href} style={{ color: K.accentDeep, fontWeight: 600 }}>{t("linkName", l.label)}</PageLink>
        ))}
        {!canAck && <span>{t("ackNoRights")}</span>}
      </div>
    </div>
  );
}

function ItemRow({ item, range, rules, canAck }: {
  item: AttentionItem; range: string; rules: AckRules | undefined; canAck: boolean;
}) {
  const t = useST();
  const w = useWords();
  const phone = useIsPhone();
  const { formatDateTime } = useFormat();
  const [open, setOpen] = useState(false);
  const title = stripInternalRefs(w.text(item.msg, item.title));
  const cut = phone || open ? { overflowWrap: "anywhere" as const }
    : { whiteSpace: "nowrap" as const, overflow: "hidden", textOverflow: "ellipsis" };
  return (
    <div role="listitem" data-testid={`status-att-${item.id}`}
      style={{ display: "grid", gap: SPACE.xs, padding: `${phone ? SPACE.sm : SPACE["2xs"]} ${SPACE.sm}`, border: `1px solid ${K.line}`, borderRadius: 8,
        background: K.card, minWidth: 0 }}>
      <div style={rowWrap}>
        <Badge tone={levelTone(item.severity) as Tone}>{item.severity.toUpperCase()}</Badge>
        <Badge tone="neutral" dot={false}>{w.app(item.app)}</Badge>
        {item.status !== "open" && <Badge tone="info" dot={false}>{stateLabel(item.status, t)}</Badge>}
        <span style={{ flex: "1 1 240px", minWidth: 0, fontSize: TYPE.small, fontWeight: 600, color: K.ink, ...cut }} title={title}
          data-testid={`status-att-${item.id}-title`}>{title}</span>
        {item.since && <span style={small}>{t("since", formatDateTime(item.since))}</span>}
        <LinkButton size="sm" tone="muted" aria-expanded={open} aria-controls={`status-att-${item.id}-more`}
          onClick={() => setOpen((o) => !o)} testId={`status-att-${item.id}-details`}>
          {open ? t("hideDetails") : t("details")}</LinkButton>
        <AckControls item={item} rules={rules} range={range} canAck={canAck} />
        <AssistButton itemId={item.id} title={w.text(item.msg, item.title)} range={range} />
      </div>
      {open && <ItemMore item={item} w={w} canAck={canAck} />}
    </div>
  );
}

/** Severity and status chips and the sort: behind "Filter and sort", shown while one of them is in use. */
function Tools({ items, view, setView }: { items: AttentionItem[]; view: View; setView: SetView }) {
  const t = useST();
  const sev = countBy(items, (i) => i.severity);
  const st = countBy(items, (i) => i.status);
  const sort = parseSort(view.sort.att, SORT_DEFAULT);
  return (
    <div style={rowWrap} data-testid="status-att-tools">
      <ChipFilter label={t("severity")} testId="status-sev" value={view.sev} onChange={(f) => setView((v) => ({ sev: f(v.sev) }))}
        options={SEVERITIES.map((s) => ({ value: s, label: s.toUpperCase(), count: sev[s] ?? 0 }))} />
      <ChipFilter label={t("status")} testId="status-st" value={view.st} onChange={(f) => setView((v) => ({ st: f(v.st) }))}
        options={ITEM_STATES.filter((s) => s === "open" || st[s]).map((s) => ({ value: s,
          label: stateLabel(s, t), count: st[s] ?? 0 }))} />
      <span style={{ marginLeft: "auto" }}>
        <SortSelect label={t("sortBy")} value={`${sort.col}:${sort.dir}`}
          onChange={(s) => setView((v) => ({ sort: withSort(v.sort, "att", s === SORT_DEFAULT ? "" : s) }))}
          options={sortOptions([{ col: "severity", label: t("sortSeverity") }, { col: "since",
            label: t("sortSince") }, { col: "app", label: t("sortApp") }])} />
      </span>
    </div>
  );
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

/** The items of the apps in view (a drill item only when drills are shown), the rows the filters leave in the chosen
 *  order, and the first of them. */
function listOf(items: AttentionItem[], view: View, drills: boolean, limit: number | null | undefined) {
  const scoped = filterAttention(items.filter((i) => drills || !isDrill(i)), { apps: view.apps, sev: [], st: [] });
  const sort = parseSort(view.sort.att, SORT_DEFAULT);
  const rows = sortRows(filterAttention(scoped, view), sortValue(sort.col), sort.dir);
  return { scoped, rows, first: firstRows(rows, limit),
    inUse: [view.sev.length, view.st.length, view.sort.att].some(Boolean) };
}

function Rows({ rows, range, rules, canAck }: {
  rows: AttentionItem[]; range: string; rules: AckRules | undefined; canAck: boolean;
}) {
  if (rows.length === 0) return null;
  return (
    <div role="list" style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.xs }} data-testid="status-attention">
      {rows.map((i) => <ItemRow key={i.id} item={i} range={range} rules={rules} canAck={canAck} />)}
    </div>
  );
}

/** The rows and, on one line under them, "Show all", the filters, the drills and the card's closed lists (`children`). */
export function Attention({ items, limit, view, setView, rules, canAck, drills, onDrills, children }: {
  items: AttentionItem[]; limit: number | null | undefined; view: View; setView: SetView; rules: AckRules | undefined;
  canAck: boolean; drills: boolean; onDrills: () => void; children: ReactNode;
}) {
  const t = useST();
  const [all, setAll] = useState(false);
  const [tools, setTools] = useState(false);
  const { scoped, rows, first, inUse } = listOf(items, view, drills, limit);
  return (
    <>
      {(tools || inUse) && <Tools items={scoped} view={view} setView={setView} />}
      <Rows rows={all ? rows : first} range={view.range} rules={rules} canAck={canAck} />
      {scoped.length > 0 && rows.length === 0 && <span style={small}>{t("noAttention")}</span>}
      <div style={{ ...rowWrap, alignItems: "flex-start", columnGap: SPACE.lg }}>
        {first.length < rows.length && (
          <LinkButton size="sm" aria-expanded={all} onClick={() => setAll((a) => !a)} testId="status-att-all">
            {all ? t("showFewer") : t("showAllItems", rows.length)}</LinkButton>)}
        {!inUse && scoped.length > 0 && (
          <LinkButton size="sm" tone="muted" aria-expanded={tools} onClick={() => setTools((o) => !o)}
            testId="status-att-filter">{t("filterSort")}</LinkButton>)}
        <DrillToggle count={items.filter(isDrill).length} shown={drills} onToggle={onDrills} />
        {children}
      </div>
    </>
  );
}
