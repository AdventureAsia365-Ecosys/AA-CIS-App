// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/NeedsYouNow.tsx
// AA-1234 (root D5 "Today inbox") — the "what is waiting on me, and what do I do first" list at the top of a Today
// page. It grows out of the My work tiles (CIS /admin/my-work, Booking MyWorkBand): the same queues, plus named items,
// in urgency bands instead of subsystem groups.
//
//   <NeedsYouNow rows={data?.rows} sources={sources} now={Date.parse(data.generated_at)}
//     nextJob={{ label: "Content has 25 tasks waiting", href: "/admin/supply-content" }} actions={<Refresh />} />
//
// What it draws (rules in core/needsYouNow.ts, pure and unit tested):
// - Bands Late → Due today → Decide → Do → Waiting → Keep an eye on. Each row has one action (a link into the owning
//   page: the kit never approves or pays in place), its age ("waiting 3 d") and its due chip ("2 d late",
//   "due 17:00"). A band shows `perBand` rows and folds the rest behind "Show N more". Watch rows are never added to
//   the total.
// - A QUEUE row is a backlog as one row (its count, its oldest item, one link): never one row per tour.
// - Queues with nothing waiting fold into one line at the end ("Nothing waiting in N queues", opens to list them).
// - Sources: one chip per place the rows were read from, with the time it answered ("Booking · checked 08:12"); a
//   failed source keeps its last rows and says "could not refresh, last checked 07:40" with a Retry. The total of a
//   page with a missing source reads "At least n", and a zero is "All clear" ONLY when every source answered.
// - Loading (`rows` undefined): a skeleton of fixed height (`reserveRows` rows); the loaded body keeps at least that
//   height, so the content under it does not jump when the rows arrive (CLS < 0.1).
// - Nothing waiting: "All clear" (every source answered) or "not an all clear yet", and the `nextJob` link, so an
//   empty page still points at useful work.
// `now` is the time the counts were taken (the summary's generated_at): ages never read the clock during render, so
// server and client print the same text.

import { createElement, useId, useState, type CSSProperties, type ReactNode } from "react";
import { CheckCircle2, ChevronDown, ChevronRight, RefreshCw } from "lucide-react";
import { Button, ButtonStyles, BUTTON_CLASS, IconButton, LinkButton } from "./Buttons";
import { SkeletonBar, SkeletonStyle, TONE, type Tone } from "./primitives";
import { formatDay } from "./format";
import { K, TYPE, RADIUS, sans, SPACE, BTN_RADIUS, formatDate, formatDateTime } from "./tokens";
import { KitLink, type KitLinkComponent } from "./KitLink";
import { NEEDS_MESSAGES } from "./needsYouNow.messages";
import {
  ageParts, bandCount, bandOf, dueParts, needsTotal, rowCount, splitNeeds,
  type DurationParts, type NeedsBand, type NeedsItem, type NeedsQueue, type NeedsRow, type NeedsSource, type NeedsTotal,
} from "./needsYouNow";
import { useLang, useT } from "./useI18n";
import type { Lang, Translator } from "./i18n";

/** Height of one row (two text lines): fixed, so the skeleton and the loaded list take the same room. */
export const NEEDS_ROW_HEIGHT = 56;
const BAND_HEAD_HEIGHT = 28;
const ROW_GAP = 0;

const BAND_TONE: Record<NeedsBand, Tone> = {
  late: "danger", due_today: "warning", decide: "purple", do: "info", waiting: "info", watch: "neutral",
};
/** The band stripe on the row's left edge (a strong colour, not the soft fill). */
// S308 v2: the stripe takes the tone's solid colour (the status roles of tokens.css), as the KPI tone edge does.
const BAND_STRIPE: Record<NeedsBand, string> = {
  late: TONE.danger.solid, due_today: TONE.warning.solid, decide: TONE.purple.solid, do: TONE.info.solid,
  waiting: TONE.info.solid, watch: TONE.neutral.solid,
};
const BAND_LABEL = {
  late: "bandLate", due_today: "bandDueToday", decide: "bandDecide", do: "bandDo", waiting: "bandWaiting",
  watch: "bandWatch",
} as const;

type T = Translator<typeof NEEDS_MESSAGES.en>;

function durationText(d: DurationParts, t: T): string {
  return d.unit === "min" ? t("durMin", d.n) : d.unit === "h" ? t("durH", d.n) : t("durD", d.n);
}

const TIME_LOCALE: Record<Lang, string> = { en: "en-GB", vi: "vi-VN" };

/** "08:12" in the viewer's zone on the day of `now`, else the day and time. */
function clockText(iso: string, now: number, lang: Lang): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return sameLocalDay(d.getTime(), now) ? hhmm(d, lang) : formatDateTime(d, lang);
}

function hhmm(d: Date, lang: Lang): string {
  return d.toLocaleTimeString(TIME_LOCALE[lang], { hour: "2-digit", minute: "2-digit", hour12: false });
}

function sameLocalDay(a: number, b: number): boolean {
  return new Date(a).toDateString() === new Date(b).toDateString();
}

/** A due time within the next 24 h: "17:00" today, "tomorrow 00:30" on the next day (viewer's zone). */
function soonText(at: number, now: number, lang: Lang, t: T): string {
  const time = hhmm(new Date(at), lang);
  return sameLocalDay(at, now) ? time : t("tomorrowAt", time);
}

// ── chips ────────────────────────────────────────────────────────────────────────────────────────────────────────

/** A small pill. `shrink`: it may narrow (ending in an ellipsis, its title keeps the words) to leave room for a button
 *  beside it, as a source chip does for its Retry on a phone. */
function Chip({ tone, children, testId, title, shrink }: {
  tone: Tone; children: ReactNode; testId?: string; title?: string; shrink?: boolean;
}) {
  return (
    <span
      data-testid={testId}
      title={title}
      style={{
        display: "inline-block", flexShrink: shrink ? 1 : 0, minWidth: shrink ? 0 : undefined, maxWidth: "100%", padding: `${SPACE["2xs"]} ${SPACE.sm}`,
        borderRadius: RADIUS.pill, background: TONE[tone].bg, color: TONE[tone].fg, fontSize: TYPE.caption,
        fontWeight: 600, lineHeight: "18px", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis",
        boxSizing: "border-box",
      }}
    >
      {children}
    </span>
  );
}

/** The due chip of a row: "2 d late" (red), "due 17:00" within a day (amber), "due 12 Dec" later (grey). */
export function DueChip({ dueAt, now }: { dueAt: string | null | undefined; now: number }) {
  const t = useT(NEEDS_MESSAGES);
  const lang = useLang();
  const p = dueParts(dueAt, now);
  if (!p || !dueAt) return null;
  if (p.kind === "late") return <Chip tone="danger" testId="kit-needs-due">{t("lateBy", durationText(p.by, t))}</Chip>;
  const when = p.kind === "soon"
    ? soonText(p.at, now, lang, t)
    : p.dayOnly ? formatDay(dueAt, lang) : formatDate(dueAt, lang);
  return (
    <Chip tone={p.kind === "soon" ? "warning" : "neutral"} testId="kit-needs-due">
      <time dateTime={dueAt} suppressHydrationWarning>{t("dueAt", when)}</time>
    </Chip>
  );
}

const SOURCE_TONE: Record<NeedsSource["state"], Tone> = { ok: "success", loading: "neutral", error: "danger" };

/** The words of a source chip (the checked-at time follows them). */
function sourceText(s: NeedsSource, t: T): string {
  if (s.state === "loading") return t("sourceChecking", s.label);
  if (s.state === "ok") return t("sourceChecked", s.label);
  return s.checkedAt ? t("sourceStale", s.label) : t("sourceFailed", s.label);
}

/** How an app writes a source's checked-at time (ISO in, text out), e.g. in the agency's zone with the zone named. */
export type NeedsClock = (iso: string, now: number) => string;

function SourceChip({ source: s, now, clock }: { source: NeedsSource; now: number; clock?: NeedsClock }) {
  const t = useT(NEEDS_MESSAGES);
  const lang = useLang();
  const showAt = !!s.checkedAt && s.state !== "loading";
  return (
    <li data-kit-needs-source={s.state} data-testid={`kit-needs-source-${s.id}`}
      style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, maxWidth: "100%", minWidth: 0 }}>
      <Chip tone={SOURCE_TONE[s.state] ?? "neutral"} title={sourceText(s, t)} shrink>
        <span>{sourceText(s, t)}</span>
        {showAt && <> <time dateTime={s.checkedAt!} suppressHydrationWarning>{clock ? clock(s.checkedAt!, now) : clockText(s.checkedAt!, now, lang)}</time></>}
      </Chip>
      {s.state === "error" && s.onRetry && (
        <IconButton label={t("retrySource", s.label)} size="sm" variant="plain" round onClick={s.onRetry}
          testId={`kit-needs-retry-${s.id}`}>
          <RefreshCw size={14} />
        </IconButton>
      )}
    </li>
  );
}

/** One chip per source: "CIS · checked 08:12", "Booking · checking…", "Partner · did not answer [Retry]". */
export function NeedsYouNowSources({ sources, now, clock }: { sources: readonly NeedsSource[]; now: number; clock?: NeedsClock }) {
  const t = useT(NEEDS_MESSAGES);
  if (!sources.length) return null;
  return (
    <ul aria-label={t("sources")} data-testid="kit-needs-sources"
      style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, margin: 0, padding: 0, listStyle: "none" }}>
      {sources.map((s) => <SourceChip key={s.id} source={s} now={now} clock={clock} />)}
    </ul>
  );
}

// ── rows ─────────────────────────────────────────────────────────────────────────────────────────────────────────

/** The row's one action. Its accessible name says which row it opens ("Open: Tours without a cover photo"), so a
 *  screen reader's list of links tells the rows apart; the visible label starts that name (WCAG 2.5.3) and its full
 *  text is the title when the label is cut. */
function ActionLink({ href, label, name, linkAs, testId }: {
  href: string; label: string; name: string; linkAs?: KitLinkComponent; testId?: string;
}) {
  const t = useT(NEEDS_MESSAGES);
  return (
    <>
      <ButtonStyles />
      <KitLink linkAs={linkAs}
        href={href}
        aria-label={t("actionFor", label, name)}
        title={label}
        className={`${BUTTON_CLASS} aa-kit-btn--secondary`}
        data-testid={testId}
        style={{
          display: "inline-flex", alignItems: "center", flexShrink: 0, maxWidth: "40%", padding: `${SPACE.xs} ${SPACE.md}`,
          borderRadius: BTN_RADIUS, border: `1px solid ${K.accentBorder}`, color: K.accentDeep, background: "transparent",
          fontFamily: sans, fontSize: TYPE.caption, fontWeight: 600, textDecoration: "none", whiteSpace: "nowrap",
          overflow: "hidden", textOverflow: "ellipsis",
        }}
      >
        {label}
      </KitLink>
    </>
  );
}

const ROW: CSSProperties = {
  display: "flex", alignItems: "center", gap: SPACE.md, height: NEEDS_ROW_HEIGHT, boxSizing: "border-box",
  padding: `0 ${SPACE.md} 0 ${SPACE.lg}`, borderBottom: `1px solid ${K.line2}`, minWidth: 0,
};
const LINE1: CSSProperties = {
  fontSize: TYPE.small, fontWeight: 600, color: K.ink, lineHeight: "20px", whiteSpace: "nowrap", overflow: "hidden",
  textOverflow: "ellipsis", minWidth: 0,
};
const LINE2: CSSProperties = {
  display: "flex", alignItems: "center", gap: SPACE.sm, fontSize: TYPE.caption, color: K.muted, lineHeight: "18px",
  whiteSpace: "nowrap", overflow: "hidden", minWidth: 0,
};
const ELLIPSIS: CSSProperties = { overflow: "hidden", textOverflow: "ellipsis", minWidth: 0 };

function stripe(band: NeedsBand): CSSProperties {
  return { boxShadow: `inset 3px 0 0 ${BAND_STRIPE[band]}` };
}

/** One named object: type and title, then due chip, age and reason; one action on the right. */
export function NeedsYouNowRow({ item, now, linkAs }: { item: NeedsItem; now: number; linkAs?: KitLinkComponent }) {
  const t = useT(NEEDS_MESSAGES);
  const band = bandOf(item);
  const age = ageParts(item.since, now);
  return (
    <li data-kit-needs-row="item" data-band={band} data-testid={`kit-needs-row-${item.id}`} style={{ ...ROW, ...stripe(band) }}>
      <div style={{ display: "flex", flexDirection: "column", flex: 1, minWidth: 0 }}>
        <div style={LINE1} title={item.type ? `${item.type} · ${item.title}` : item.title}>
          {item.type && <span style={{ color: K.muted, fontWeight: 500 }}>{item.type} · </span>}
          {item.title}
        </div>
        <div style={LINE2}>
          <DueChip dueAt={item.dueAt} now={now} />
          {age && <span style={{ flexShrink: 0 }}>{t("waitingFor", durationText(age, t))}</span>}
          {item.reason && <span style={ELLIPSIS} title={item.reason}>{item.reason}</span>}
        </div>
      </div>
      <ActionLink href={item.action.href} label={item.action.label} name={item.title} linkAs={linkAs}
        testId={`kit-needs-action-${item.id}`} />
    </li>
  );
}

/** A backlog as one row: the count in a pill, the queue's name, "n waiting · oldest 3 d", one link. */
export function NeedsYouNowQueueRow({ queue, now, linkAs }: { queue: NeedsQueue; now: number; linkAs?: KitLinkComponent }) {
  const t = useT(NEEDS_MESSAGES);
  const band = bandOf(queue);
  const available = queue.available !== false;
  const n = rowCount(queue);
  const age = available && n > 0 ? ageParts(queue.oldestAt, now) : null;
  return (
    <li data-kit-needs-row="queue" data-band={band} data-testid={`kit-needs-row-${queue.id}`} style={{ ...ROW, ...stripe(band) }}>
      <span
        aria-hidden="true"
        style={{
          minWidth: 36, flexShrink: 0, textAlign: "center", padding: `${SPACE["2xs"]} ${SPACE.sm}`, borderRadius: RADIUS.pill,
          background: TONE[BAND_TONE[band]].bg, color: TONE[BAND_TONE[band]].fg, fontSize: TYPE.small, fontWeight: 700,
          fontVariantNumeric: "tabular-nums", boxSizing: "border-box",
        }}
      >
        {available ? n : "—"}
      </span>
      <div style={{ display: "flex", flexDirection: "column", flex: 1, minWidth: 0 }}>
        <div style={LINE1} title={queue.label}>{queue.label}</div>
        <div style={LINE2}>
          <DueChip dueAt={queue.dueAt} now={now} />
          <span style={ELLIPSIS}>
            {available ? t("queueCount", n) : t("notAvailable")}
            {age ? ` · ${t("oldest", durationText(age, t))}` : ""}
          </span>
        </div>
      </div>
      <ActionLink href={queue.href} label={queue.actionLabel ?? t("open")} name={queue.label} linkAs={linkAs}
        testId={`kit-needs-action-${queue.id}`} />
    </li>
  );
}

function RowView({ row, now, linkAs }: { row: NeedsRow; now: number; linkAs?: KitLinkComponent }) {
  return row.kind === "item"
    ? <NeedsYouNowRow item={row} now={now} linkAs={linkAs} />
    : <NeedsYouNowQueueRow queue={row} now={now} linkAs={linkAs} />;
}

const LIST: CSSProperties = { margin: 0, padding: 0, listStyle: "none", borderTop: `1px solid ${K.line2}` };

export type NeedsHeadingLevel = 2 | 3 | 4 | 5;

/** A heading of the given level (h2…h6). */
function Heading({ level, children, ...rest }: { level: number; id?: string; style?: CSSProperties; children: ReactNode }) {
  return createElement(`h${Math.min(6, Math.max(2, level))}`, rest, children);
}

/** One band: its heading (a dot in the band colour, the label, the items it stands for), the first `perBand` rows,
 *  "Show N more". The count is the sum of the rows' counts (a queue row of 312 adds 312), the same number the total
 *  adds up. */
function Band({ band, rows, now, perBand, level, linkAs }: {
  band: NeedsBand; rows: NeedsRow[]; now: number; perBand: number; level: number; linkAs?: KitLinkComponent;
}) {
  const t = useT(NEEDS_MESSAGES);
  const headingId = useId();
  const listId = useId();
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, perBand);
  const hidden = rows.length - shown.length;
  const tone = TONE[BAND_TONE[band]];
  const count = bandCount(rows);
  return (
    <section aria-labelledby={headingId} data-kit-needs-band={band} style={{ display: "flex", flexDirection: "column", minWidth: 0 }}>
      <Heading level={level} id={headingId} style={{
        display: "flex", alignItems: "center", gap: SPACE.sm, height: BAND_HEAD_HEIGHT, margin: 0, fontSize: TYPE.caption,
        fontWeight: 700, color: K.ink, textTransform: "uppercase", letterSpacing: "0.06em",
      }}>
        <span aria-hidden="true" style={{ width: 8, height: 8, borderRadius: RADIUS.pill, background: BAND_STRIPE[band], flexShrink: 0 }} />
        {t(BAND_LABEL[band])}
        <span data-kit-needs-band-count={count} title={t("bandCount", count)} style={{
          padding: `0 ${SPACE.sm}`, borderRadius: RADIUS.pill, background: tone.bg, color: tone.fg,
          fontVariantNumeric: "tabular-nums", letterSpacing: 0,
        }}>{count}</span>
        {band === "watch" && (
          <span style={{ color: K.muted, fontWeight: 400, textTransform: "none", letterSpacing: 0 }}>{t("bandWatchNote")}</span>
        )}
      </Heading>
      <ul id={listId} style={LIST}>
        {shown.map((r) => <RowView key={r.id} row={r} now={now} linkAs={linkAs} />)}
      </ul>
      {(hidden > 0 || all) && rows.length > perBand && (
        <span style={{ paddingTop: SPACE.xs }}>
          <LinkButton size="sm" tone="muted" aria-expanded={all} aria-controls={listId} onClick={() => setAll((v) => !v)}
            testId={`kit-needs-more-${band}`}>
            {all ? t("showLess") : t("showMore", hidden)}
          </LinkButton>
        </span>
      )}
    </section>
  );
}

/** The queues with nothing waiting, folded into one line that opens to list them. */
function EmptyQueues({ queues, linkAs }: { queues: NeedsQueue[]; linkAs?: KitLinkComponent }) {
  const t = useT(NEEDS_MESSAGES);
  const listId = useId();
  const [open, setOpen] = useState(false);
  return (
    <div data-kit-needs-empty-queues="" style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      <span>
        <Button variant="ghost" size="sm" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-controls={listId}
          testId="kit-needs-empty-toggle">
          {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />} {t("emptyQueues", queues.length)}
        </Button>
      </span>
      {open && (
        <ul id={listId} style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexWrap: "wrap", gap: SPACE.sm }}>
          {queues.map((q) => (
            <li key={q.id}>
              <KitLink linkAs={linkAs} href={q.href} data-testid={`kit-needs-empty-${q.id}`}
                style={{ fontSize: TYPE.caption, color: K.muted, textDecoration: "underline", textUnderlineOffset: 2 }}>
                {q.label} · 0
              </KitLink>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The fixed-height loading state: one band heading and `rows` row placeholders of the real row height. */
export function NeedsYouNowSkeleton({ rows = 4 }: { rows?: number }) {
  const t = useT(NEEDS_MESSAGES);
  return (
    <div role="status" aria-label={t("loadingRows")} data-kit-needs-skeleton=""
      style={{ display: "flex", flexDirection: "column", height: reservedHeight(rows), overflow: "hidden" }}>
      <SkeletonStyle />
      <div style={{ height: BAND_HEAD_HEIGHT, display: "flex", alignItems: "center" }}>
        <SkeletonBar w={96} h={10} />
      </div>
      <div style={{ borderTop: `1px solid ${K.line2}` }}>
        {Array.from({ length: rows }).map((_, i) => (
          <div key={i} style={{ ...ROW, gap: SPACE.md }}>
            <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, flex: 1, minWidth: 0 }}>
              <SkeletonBar w={`${60 - (i % 3) * 10}%`} h={12} />
              <SkeletonBar w={`${35 - (i % 2) * 10}%`} h={10} />
            </div>
            <SkeletonBar w={64} h={24} r={RADIUS.pill} />
          </div>
        ))}
      </div>
    </div>
  );
}

function reservedHeight(rows: number): number {
  return BAND_HEAD_HEIGHT + Math.max(1, rows) * (NEEDS_ROW_HEIGHT + ROW_GAP) + 1;
}

// ── the whole block ──────────────────────────────────────────────────────────────────────────────────────────────

export type NeedsYouNowProps = {
  /** The rows from the app's open-items summary; undefined while loading (skeleton). */
  rows: readonly NeedsRow[] | undefined;
  /** When the counts were taken (ms): ages and "due" are measured from it, never from the render clock. */
  now: number;
  /** Where the rows came from; a zero is "All clear" only when every source is "ok". Leave it out for one source. */
  sources?: readonly NeedsSource[];
  /** AA-1459: how the source chips write their checked-at time. Default: "08:12" in the zone the code runs in, which
   *  differs between the server render and the browser; an app that knows the reader's zone passes one formatter
   *  here so every chip prints the same clock. */
  clock?: NeedsClock;
  /** The heading; default "Needs you now". */
  title?: string;
  /** The level of the block's heading (default 2); the band headings are one level below. Use 3 when the block sits
   *  under an existing h2 section of the page. */
  headingLevel?: NeedsHeadingLevel;
  /** Rows per band before "Show N more" (default 5). */
  perBand?: number;
  /** Rows the skeleton shows and the loaded body keeps room for (default 4). */
  reserveRows?: number;
  /** Where to go when nothing is waiting ("Content has 25 tasks waiting"). */
  nextJob?: { label: string; href: string };
  /** The header's right side (Refresh, role chips). */
  actions?: ReactNode;
  /** The link component for this block (default the KitLinkProvider's, else <a>). */
  linkAs?: KitLinkComponent;
  testId?: string;
  style?: CSSProperties;
  /** For Tailwind apps (Booking); inline-style apps leave it out. */
  className?: string;
};

/** The sentence under the heading: loading, the all clear, or the total (a floor when a source is missing) with the
 *  late count and the sources that did not answer. A zero with rows still shown (watch rows, or queues kept out of
 *  the total) is not called "all clear": it says nothing counted is waiting and the rows below are not in the total. */
function summaryText(sum: NeedsTotal, loading: boolean, shownRows: boolean, t: T): string {
  if (loading) return t("loadingRows");
  if (sum.allClear) return shownRows ? t("noneCounted") : t("allClear");
  if (sum.total === 0) {
    return sum.failed.length ? t("zeroUnconfirmed", sum.failed.join(", ")) : t("sourcesPending", sum.pending.join(", "));
  }
  const parts = [sum.complete ? t("totalWaiting", sum.total) : t("atLeast", sum.total)];
  if (sum.late) parts.push(t("totalLate", sum.late));
  let text = parts.join(" · ");
  if (sum.failed.length) text += `. ${t("sourcesFailed", sum.failed.join(", "))}`;
  else if (sum.pending.length) text += `. ${t("sourcesPending", sum.pending.join(", "))}`;
  return text;
}

function NeedsHeader({ headingId, title, level, sum, loading, shownRows, actions }: {
  headingId: string; title?: string; level: number; sum: NeedsTotal; loading: boolean; shownRows: boolean; actions?: ReactNode;
}) {
  const t = useT(NEEDS_MESSAGES);
  const badgeTone = TONE[sum.late ? "danger" : "accent"];
  return (
    <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: SPACE.md, flexWrap: "wrap" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, minWidth: 0, flex: "1 1 240px" }}>
        <Heading level={level} id={headingId} style={{ display: "flex", alignItems: "center", gap: SPACE.sm, margin: 0, fontSize: TYPE.h3, fontWeight: 700, color: K.ink }}>
          {title ?? t("title")}
          {!loading && sum.total > 0 && (
            <span data-kit-needs-total={sum.total} aria-hidden="true" style={{
              padding: `0 ${SPACE.sm}`, borderRadius: RADIUS.pill, background: badgeTone.bg, color: badgeTone.fg,
              fontSize: TYPE.small, fontWeight: 700, fontVariantNumeric: "tabular-nums",
            }}>
              {sum.complete ? sum.total : `${sum.total}+`}
            </span>
          )}
        </Heading>
        <p aria-live="polite" data-testid="kit-needs-summary"
          style={{ margin: 0, fontSize: TYPE.small, color: sum.failed.length ? K.ink : K.muted, minHeight: 18 }}>
          {summaryText(sum, loading, shownRows, t)}
        </p>
      </div>
      {actions && <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap" }}>{actions}</div>}
    </div>
  );
}

/** Nothing waiting: "All clear" only when every source answered, else "not an all clear yet"; then the next job. */
function NeedsEmpty({ allClear, nextJob, linkAs }: {
  allClear: boolean; nextJob?: { label: string; href: string }; linkAs?: KitLinkComponent;
}) {
  const t = useT(NEEDS_MESSAGES);
  return (
    <div data-kit-needs-empty={allClear ? "all-clear" : "unconfirmed"} style={{
      display: "flex", flexDirection: "column", alignItems: "flex-start", gap: SPACE.sm, padding: `${SPACE.md} 0`,
    }}>
      {allClear ? (
        <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm, fontSize: TYPE.body, fontWeight: 600, color: K.ink }}>
          <CheckCircle2 size={18} color={K.success} aria-hidden="true" />
          {t("allClearTitle")}
        </span>
      ) : (
        <span style={{ fontSize: TYPE.small, color: K.muted }}>{t("notAllClear")}</span>
      )}
      {nextJob && (
        <KitLink linkAs={linkAs} href={nextJob.href} data-testid="kit-needs-next-job"
          style={{ fontSize: TYPE.small, fontWeight: 600, color: K.accentDeep, textDecoration: "none" }}>
          {t("nextJob", nextJob.label)} →
        </KitLink>
      )}
    </div>
  );
}

function NeedsBody({ split, sum, now, perBand, reserveRows, level, nextJob, linkAs }: {
  split: ReturnType<typeof splitNeeds>; sum: NeedsTotal; now: number; perBand: number; reserveRows: number;
  level: number; nextJob?: { label: string; href: string }; linkAs?: KitLinkComponent;
}) {
  const { bands, empty } = split;
  return (
    <div data-kit-needs-body="" style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minHeight: reservedHeight(reserveRows), minWidth: 0 }}>
      {bands.map((b) => (
        <Band key={b.band} band={b.band} rows={b.rows} now={now} perBand={Math.max(1, perBand)} level={level + 1} linkAs={linkAs} />
      ))}
      {bands.length === 0 && <NeedsEmpty allClear={sum.allClear} nextJob={nextJob} linkAs={linkAs} />}
      {empty.length > 0 && <EmptyQueues queues={empty} linkAs={linkAs} />}
    </div>
  );
}

export function NeedsYouNow(props: NeedsYouNowProps) {
  const { rows, now, sources = [], clock, title, headingLevel = 2, perBand = 5, reserveRows = 4, nextJob, actions, linkAs, testId,
    style, className } = props;
  const headingId = useId();
  const loading = rows === undefined;
  const sum = needsTotal(rows ?? [], sources);
  const split = splitNeeds(rows ?? []);
  return (
    <section
      aria-labelledby={headingId}
      aria-busy={loading || undefined}
      data-kit-needs=""
      data-testid={testId ?? "kit-needs-you-now"}
      className={className}
      style={{
        display: "flex", flexDirection: "column", gap: SPACE.md, minWidth: 0, padding: SPACE.lg,
        borderRadius: RADIUS.lg, border: `1px solid ${K.line}`, background: K.card, boxShadow: K.elev1,
        fontFamily: sans, ...style,
      }}
    >
      <NeedsHeader headingId={headingId} title={title} level={headingLevel} sum={sum} loading={loading}
        shownRows={split.bands.length > 0} actions={actions} />
      <NeedsYouNowSources sources={sources} now={now} clock={clock} />
      {loading
        ? <NeedsYouNowSkeleton rows={reserveRows} />
        : <NeedsBody split={split} sum={sum} now={now} perBand={perBand} reserveRows={reserveRows} level={headingLevel}
          nextJob={nextJob} linkAs={linkAs} />}
    </section>
  );
}
