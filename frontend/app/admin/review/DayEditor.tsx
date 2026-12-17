"use client";
// app/admin/review/DayEditor.tsx
// AA-1376 (S305 UX rework) — one itinerary day of the Review Queue workspace, two panes side by side: the source day
// on the left (always visible, read only, muted) and ONE editor for the day's text on the right with the finding
// spans highlighted inside it (HighlightTextarea), the findings listed under it with their full labels. The heading's
// "Day N — " prefix stays locked; its title is a one-line editor with its own highlights. Clicking a finding selects
// its words in the editor. Under 1024 px the panes stack and the source day folds under the editor.
// The text before Day 1 (or the whole itinerary when no day heading can be read) uses the same editor
// (PreambleEditor).

import { Lock, RotateCcw } from "lucide-react";
import { useId } from "react";
import {
  Badge, Button, K, ListButton, RADIUS, SPACE, TYPE, sans, useMediaQuery, useT, type Tone,
} from "../../_kit";
import { HighlightTextarea, type Mark } from "./HighlightTextarea";
import { SR_ONLY } from "./ActionBar";
import { D } from "./days.messages";
import { KeptRows, SourceCheckCard } from "./SourceCheckCard";
import type { SourceActions } from "./useSourceAnswers";
import { W } from "./workspace.messages";
import {
  dayFindings, headingFindings, headingTitle, preambleFindings, sourceFor,
  type ReviewDay, type ReviewFinding, type ReviewWorkspace, type Severity, type Span,
} from "@/lib/reviewDays";
import { relocateSpans } from "@/lib/reviewWorkspace";

export const SEV_TONE: Record<Severity, Tone> = { block: "danger", confirm: "warning", warning: "info" };

export function useSevLabel() {
  const t = useT(W);
  return (s: Severity) => (s === "block" ? t("sevBlock") : s === "confirm" ? t("sevConfirm") : t("sevWarning"));
}

/** The most severe tone of a list of findings (success when empty). */
export function toneOf(findings: ReviewFinding[]): Tone {
  if (findings.some((f) => f.severity === "block")) return "danger";
  if (findings.some((f) => f.severity === "confirm")) return "warning";
  return findings.length ? "info" : "success";
}

/** What a day editor needs from the page: the finding keys, the active one, selection and editor registration. */
export type EditorLinks = {
  keyOf: Map<ReviewFinding, string>;
  activeKey: string | null;
  onSelect: (key: string) => void;
  /** Registers the textarea of an editor ("body:<index>", "title:<index>", "preamble", "field:<name>"). */
  register: (slot: string, el: HTMLTextAreaElement | null) => void;
  /** AA-1428: the answers about the source-check sentences. */
  source: SourceActions;
};

const placeOf = (f: ReviewFinding): Span => ({ start: f.start ?? 0, end: f.end ?? 0 });

/** The place of a heading's finding inside the day's title. */
function titlePlace(day: ReviewDay): (f: ReviewFinding) => Span {
  const off = titleStart(day);
  return (f) => ({ start: (f.start ?? 0) - off, end: (f.end ?? 0) - off });
}

/** A finding of one editor: its span in the edited text, `gone` once its words were rewritten. */
export type Located = { finding: ReviewFinding; key: string; span: Span | null; gone: boolean };

/** The findings' spans found again in the edited text (null: the words are gone). `spanOf` gives a finding's place in
 * `original` when it counts from elsewhere (the title starts after the heading's prefix, a list item on its line). */
export function locate(findings: ReviewFinding[], original: string, edited: string, keyOf: Map<ReviewFinding, string>,
  spanOf: (f: ReviewFinding) => Span | null = placeOf): Located[] {
  const spans = findings.map((f) => spanOf(f) ?? { start: 0, end: 0 });
  const found = relocateSpans(original, edited, spans);
  return findings.map((finding, i) => ({
    finding, key: keyOf.get(finding) ?? "", span: found[i], gone: found[i] == null && finding.start != null,
  }));
}

export function marksOf(list: Located[], activeKey: string | null, label: (s: Severity) => string): Mark[] {
  return list.filter((l) => l.span).map((l) => ({
    ...(l.span as Span), key: l.key, severity: l.finding.severity, active: l.key === activeKey,
    title: `${label(l.finding.severity)}: ${l.finding.message}`,
  }));
}

/** The findings of one editor: full severity label, the reason, "changed" once the words are gone; a click selects.
 * AA-1428: a source-check sentence is a card beside what the supplier wrote; the kept ones follow, folded. */
export function FindingRows({ ws, list, kept = [], links }: {
  ws: ReviewWorkspace; list: Located[]; kept?: ReviewFinding[]; links: EditorLinks;
}) {
  const t = useT(W);
  const rows = list.filter((l) => !l.finding.check);
  const cards = list.filter((l) => l.finding.check);
  return (
    <>
      {list.length > 0 && (
        <div style={{ marginTop: SPACE.sm }}>
          <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, marginBottom: SPACE["2xs"] }}>{t("findingsTitle")}</div>
          <PlainRows list={rows} activeKey={links.activeKey} onSelect={links.onSelect} />
          <div style={{ display: "grid", gap: SPACE.sm, marginTop: rows.length && cards.length ? SPACE.sm : 0 }}>
            {cards.map((l) => (
              <SourceCheckCard key={l.finding.check!.subject_key ?? l.key} f={l.finding} active={l.key === links.activeKey}
                gone={l.gone} selectTitle={t("findingSelect")} source={links.source} onSelect={() => links.onSelect(l.key)} />
            ))}
          </div>
        </div>
      )}
      <KeptRows ws={ws} list={kept} source={links.source} />
    </>
  );
}

function PlainRows({ list, activeKey, onSelect }: {
  list: Located[]; activeKey: string | null; onSelect: (key: string) => void;
}) {
  const t = useT(W);
  const sev = useSevLabel();
  if (!list.length) return null;
  return (
    <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: SPACE["2xs"] }}>
      {list.map((l) => {
        const gone = l.gone;
        return (
          <li key={l.key}>
            <ListButton
              selected={l.key === activeKey}
              aria-current={l.key === activeKey ? "true" : undefined}
              title={gone ? t("findingGone") : t("findingSelect")}
              onClick={() => onSelect(l.key)}
              style={{ alignItems: "flex-start", opacity: gone ? 0.7 : 1 }}
            >
              <Badge tone={gone ? "neutral" : SEV_TONE[l.finding.severity]} style={{ flexShrink: 0 }}>
                {sev(l.finding.severity)}
              </Badge>
              <span style={{ minWidth: 0, overflowWrap: "anywhere", lineHeight: 1.5, color: K.body }}>
                <span style={{ textDecoration: gone ? "line-through" : undefined }}>{l.finding.message}</span>
                {gone && <span style={{ display: "block", color: K.muted }}>{t("findingGone")}</span>}
              </span>
            </ListButton>
          </li>
        );
      })}
    </ul>
  );
}

function SourcePane({ ws, day, folded }: { ws: ReviewWorkspace; day: ReviewDay; folded: boolean }) {
  const t = useT(W);
  const td = useT(D);
  const sources = sourceFor(ws.source_days, day);
  const body = sources.length ? (
    sources.map((s) => (
      <p key={s.day} style={{ margin: `0 0 ${SPACE.sm}`, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
        {sources.length > 1 && <strong style={{ color: K.ink }}>{td("dayLabel", s.day, s.last_day)}: </strong>}
        {s.text}
      </p>
    ))
  ) : (
    <p style={{ margin: 0, color: K.muted }}>{t("sourceMissing")}</p>
  );
  const box = {
    fontFamily: sans, fontSize: TYPE.small, lineHeight: 1.7, color: K.body, background: K.panel,
    border: `1px solid ${K.line}`, borderRadius: RADIUS.md, padding: `${SPACE.sm} ${SPACE.md}`,
  };
  if (folded) {
    return (
      <details style={{ marginTop: SPACE.sm }}>
        <summary style={{ cursor: "pointer", fontSize: TYPE.caption, color: K.muted, fontWeight: 600 }}>{t("sourceShow")}</summary>
        <div style={{ ...box, marginTop: SPACE.xs }}>{body}</div>
      </details>
    );
  }
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, marginBottom: SPACE["2xs"] }}>
        {t("sourcePane")} <span style={{ fontWeight: 400 }}>· {t("sourcePaneHelp")}</span>
      </div>
      <div style={box}>{body}</div>
    </div>
  );
}

function DayHeader({ headingId, label, live, edited, readOnly, onUndo }: {
  headingId: string; label: string; live: ReviewFinding[]; edited: boolean; readOnly: boolean; onUndo: () => void;
}) {
  const t = useT(W);
  return (
    <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap", marginBottom: SPACE.md }}>
      <h3 id={headingId} style={{ margin: 0, fontSize: TYPE.h3, color: K.ink, fontWeight: 700, flexShrink: 0 }}>{label}</h3>
      <Badge tone={toneOf(live)} style={{ flexShrink: 0 }}>{live.length ? t("findingCount", live.length) : t("noFindings")}</Badge>
      {edited && <Badge tone="accent" style={{ flexShrink: 0 }}>{t("edited")}</Badge>}
      <div style={{ flex: 1 }} />
      {edited && !readOnly && (
        <Button variant="ghost" size="sm" onClick={onUndo}><RotateCcw size={12} /> {t("undo")}</Button>
      )}
    </div>
  );
}

/** The locked "Day N —" prefix and the one-line title editor after it, with the heading's findings marked. */
function TitleRow({ id, prefix, title, readOnly, marks, onTitle, register }: {
  id: string; prefix: string; title: string; readOnly: boolean; marks: Mark[]; onTitle: (v: string) => void;
  register: (el: HTMLTextAreaElement | null) => void;
}) {
  const t = useT(W);
  const td = useT(D);
  return (
    <div style={{ display: "grid", gridTemplateColumns: "auto minmax(0, 1fr)", alignItems: "center", gap: SPACE.sm,
      marginBottom: SPACE.md }}>
      <span title={td("headingLocked")} style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs,
        fontFamily: sans, fontSize: TYPE.body, color: K.muted, whiteSpace: "nowrap" }}>
        <Lock size={12} aria-hidden /> {prefix}
      </span>
      <div style={{ minWidth: 0 }}>
        <label htmlFor={id} style={SR_ONLY}>{t("titleLabel", prefix)}</label>
        <HighlightTextarea id={id} value={title} onChange={onTitle} readOnly={readOnly} singleLine
          invalid={!readOnly && title.trim() === ""} marks={marks} textareaRef={register} />
      </div>
    </div>
  );
}

/** The day's text: its editor with the findings marked, the fact legend, the findings, the folded source on narrow
 * screens. */
function BodyEditor({ ws, day, id, label, value, readOnly, marks, facts, list, links, wide, onEdit }: {
  ws: ReviewWorkspace; day: ReviewDay; id: string; label: string; value: string; readOnly: boolean; marks: Mark[];
  facts: Span[]; list: Located[]; links: EditorLinks; wide: boolean; onEdit: (v: string) => void;
}) {
  const t = useT(W);
  const legend = facts.length > 0;
  return (
    <div style={{ minWidth: 0 }}>
      <label htmlFor={id} style={{ display: "block", fontSize: TYPE.caption, fontWeight: 600, color: K.muted,
        marginBottom: SPACE["2xs"] }}>
        {t("editorLabel", label)}
      </label>
      <HighlightTextarea id={id} value={value} onChange={onEdit} readOnly={readOnly} facts={facts} marks={marks}
        describedBy={legend ? `${id}-f` : undefined} textareaRef={(el) => links.register(`body:${day.index}`, el)}
        minRows={4} />
      {legend && <p id={`${id}-f`} style={{ fontSize: TYPE.caption, color: K.muted, margin: `${SPACE.xs} 0 0` }}>{t("factLegend")}</p>}
      <FindingRows ws={ws} list={list} kept={(ws.kept ?? []).filter((f) => f.day_index === day.index)} links={links} />
      {!wide && <SourcePane ws={ws} day={day} folded />}
    </div>
  );
}

/** Where the title starts inside the heading (after the locked prefix and its spaces). */
function titleStart(day: ReviewDay): number {
  const rest = day.heading.slice(day.heading_prefix.length);
  return day.heading_prefix.length + (rest.length - rest.trimStart().length);
}

export function DayEditor({ ws, day, value, title, edited, readOnly, links, onEdit, onTitle, onUndo }: {
  ws: ReviewWorkspace; day: ReviewDay; value: string; title: string; edited: boolean; readOnly: boolean;
  links: EditorLinks; onEdit: (v: string) => void; onTitle: (v: string) => void; onUndo: () => void;
}) {
  const td = useT(D);
  const sev = useSevLabel();
  const id = useId();
  const wide = useMediaQuery("(min-width: 1024px)");
  const label = td("dayLabel", day.day, day.last_day);
  const inBody = locate(dayFindings(ws.findings, day.index), day.body, value, links.keyOf);
  const inTitle = locate(headingFindings(ws.findings, day.index), headingTitle(day), title, links.keyOf, titlePlace(day));
  const facts = relocateSpans(day.body, value, day.source_facts ?? []).filter((s): s is Span => s != null);
  const all = [...inTitle, ...inBody];
  const editor = (
    <BodyEditor ws={ws} day={day} id={`${id}-b`} label={label} value={value} readOnly={readOnly} facts={facts}
      marks={marksOf(inBody, links.activeKey, sev)} list={all} links={links} wide={wide} onEdit={onEdit} />
  );
  return (
    <section aria-labelledby={`${id}-h`} data-day-index={day.index}
      style={{ border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, background: K.card, padding: SPACE.lg, minWidth: 0 }}>
      <DayHeader headingId={`${id}-h`} label={label} live={all.filter((l) => !l.gone).map((l) => l.finding)}
        edited={edited} readOnly={readOnly} onUndo={onUndo} />
      <TitleRow id={`${id}-t`} prefix={day.heading_prefix.trim()} title={title} readOnly={readOnly}
        marks={marksOf(inTitle, links.activeKey, sev)} onTitle={onTitle}
        register={(el) => links.register(`title:${day.index}`, el)} />
      {wide ? (
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 5fr) minmax(0, 7fr)", gap: SPACE.lg, alignItems: "start" }}>
          <SourcePane ws={ws} day={day} folded={false} />
          {editor}
        </div>
      ) : editor}
    </section>
  );
}

/** The text before the first day heading, or the whole itinerary when no day heading can be read (or it is empty). */
export function PreambleEditor({ ws, value, edited, readOnly, links, onEdit, onUndo }: {
  ws: ReviewWorkspace; value: string; edited: boolean; readOnly: boolean; links: EditorLinks;
  onEdit: (v: string) => void; onUndo: () => void;
}) {
  const t = useT(W);
  const td = useT(D);
  const sev = useSevLabel();
  const id = useId();
  const whole = ws.days.length === 0;
  const list = locate(preambleFindings(ws.findings), ws.preamble, value, links.keyOf);
  return (
    <section aria-labelledby={`${id}-h`}
      style={{ border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, background: K.card, padding: SPACE.lg, minWidth: 0 }}>
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap", marginBottom: SPACE.xs }}>
        <h3 id={`${id}-h`} style={{ margin: 0, fontSize: TYPE.h3, color: K.ink, fontWeight: 700 }}>
          {whole ? td("wholeTitle") : td("preambleTitle")}
        </h3>
        {edited && <Badge tone="accent">{t("edited")}</Badge>}
        <div style={{ flex: 1 }} />
        {edited && !readOnly && (
          <Button variant="ghost" size="sm" onClick={onUndo}><RotateCcw size={12} /> {t("undo")}</Button>
        )}
      </div>
      <p style={{ fontSize: TYPE.caption, color: K.muted, margin: `0 0 ${SPACE.sm}` }}>
        {whole ? td("wholeHelp") : td("preambleHelp")}
      </p>
      <label htmlFor={`${id}-b`} style={{ display: "block", fontSize: TYPE.caption, fontWeight: 600, color: K.muted,
        marginBottom: SPACE["2xs"] }}>
        {whole ? td("wholeLabel") : td("preambleLabel")}
      </label>
      <HighlightTextarea id={`${id}-b`} value={value} onChange={onEdit} readOnly={readOnly}
        marks={marksOf(list, links.activeKey, sev)} minRows={whole ? 10 : 4}
        textareaRef={(el) => links.register("preamble", el)} />
      <FindingRows ws={ws} list={list} links={links} />
    </section>
  );
}
