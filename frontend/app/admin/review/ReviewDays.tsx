"use client";
// app/admin/review/ReviewDays.tsx
// AA-1376 — the Review Queue's per-day editor: one card per itinerary day, by default only the days with a finding.
// Each card: the heading (its "Day N — " prefix locked, its title editable, a finding in it highlighted), the day's text with every finding highlighted (the reason on hover and in the list
// under it) and the fact lines copied from the source marked, the editable text, and the source day beside it
// (collapsed). Text before the first heading gets its own card, and an itinerary with no readable day heading (or an
// empty one) is edited as one text there, so every blocking finding can be fixed in the drawer. The findings and their
// spans come from GET /admin/review-queue/{id}/findings (lib/reviewDays.ts); edits go back through joinDays in the
// parent's save.

import { Lock, RotateCcw } from "lucide-react";
import { useId, useState } from "react";
import { Badge, Button, Input, K, Textarea, sans, mono, useT, SPACE, TYPE, type Tone } from "../../_kit";
import { D } from "./days.messages";
import {
  PREAMBLE, dayFindings, headingFindings, headingTitle, highlight, preambleFindings, showPreamble, sourceFor,
  tourFindings, visibleDays,
  type ReviewDay, type ReviewFinding, type ReviewWorkspace, type Severity, type Span,
} from "@/lib/reviewDays";

const SEV_TONE: Record<Severity, Tone> = { block: "danger", confirm: "warning", warning: "info" };
const SEV_MARK: Record<Severity, { bg: string; line: string }> = {
  block: { bg: K.dangerSoft, line: K.danger },
  confirm: { bg: K.amberSoft, line: K.amber },
  warning: { bg: K.infoSoft, line: K.info },
};

function useSevLabel() {
  const t = useT(D);
  return (s: Severity) => (s === "block" ? t("sevBlock") : s === "confirm" ? t("sevConfirm") : t("sevWarning"));
}

/** The most severe tone of a list of findings (success when empty). */
function toneOf(findings: ReviewFinding[]): Tone {
  if (findings.some((f) => f.severity === "block")) return "danger";
  if (findings.some((f) => f.severity === "confirm")) return "warning";
  return findings.length ? "info" : "success";
}

const FACT_STYLE = { background: K.neutralBg, boxShadow: `inset 0 -1px 0 ${K.line}`, borderRadius: 3 };

/** The day's text with its findings marked (<mark> per span, the reason as its title) over the fact lines copied from
 * the source (a neutral background, not a finding). */
export function HighlightedText({ text, findings, facts = [] }: { text: string; findings: ReviewFinding[]; facts?: Span[] }) {
  const sev = useSevLabel();
  const t = useT(D);
  return (
    <div
      style={{
        fontFamily: sans, fontSize: TYPE.small, color: K.body, lineHeight: 1.7, whiteSpace: "pre-wrap",
        padding: `${SPACE.sm} ${SPACE.sm}`, borderRadius: 6, background: K.bg, border: `1px solid ${K.line}`,
      }}
    >
      {highlight(text, findings, facts).map((p, i) =>
        p.finding ? (
          <mark
            key={i}
            title={`${sev(p.finding.severity)}: ${p.finding.message}`}
            style={{
              background: SEV_MARK[p.finding.severity].bg, color: K.ink, borderRadius: 3, padding: `0 ${SPACE["2xs"]}`,
              boxShadow: `inset 0 -2px 0 ${SEV_MARK[p.finding.severity].line}`,
            }}
          >
            {p.text}
          </mark>
        ) : p.fact ? (
          <span key={i} title={t("factCopied")} style={FACT_STYLE}>{p.text}</span>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </div>
  );
}

/** A day heading with the findings inside it marked, on one line (the heading's own style). */
function HeadingText({ text, findings }: { text: string; findings: ReviewFinding[] }) {
  const sev = useSevLabel();
  return (
    <>
      {highlight(text, findings).map((p, i) =>
        p.finding ? (
          <mark key={i} title={`${sev(p.finding.severity)}: ${p.finding.message}`}
            style={{ background: SEV_MARK[p.finding.severity].bg, color: K.ink, borderRadius: 3,
              boxShadow: `inset 0 -2px 0 ${SEV_MARK[p.finding.severity].line}` }}>
            {p.text}
          </mark>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </>
  );
}

export function FindingList({ findings }: { findings: ReviewFinding[] }) {
  const sev = useSevLabel();
  if (!findings.length) return null;
  return (
    <ul style={{ listStyle: "none", margin: `${SPACE.xs} 0 0`, padding: 0, display: "grid", gap: SPACE.xs }}>
      {findings.map((f, i) => (
        <li key={i} style={{ display: "flex", gap: SPACE.sm, alignItems: "baseline", fontSize: TYPE.caption, color: K.body }}>
          {/* never shrunk by a long message beside it (a cut "Confir…" at 1440 px) */}
          <Badge tone={SEV_TONE[f.severity]} style={{ flexShrink: 0 }}>{sev(f.severity)}</Badge>
          <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>{f.message}</span>
        </li>
      ))}
    </ul>
  );
}

/** The findings in a day heading and its title input after the locked "Day N — " prefix (nothing when read-only and
 * the heading is clean). */
function HeadingEdit({ id, prefix, title, findings, readOnly, onTitle }: {
  id: string; prefix: string; title: string; findings: ReviewFinding[]; readOnly: boolean; onTitle: (v: string) => void;
}) {
  const t = useT(D);
  if (readOnly && findings.length === 0) return null;
  return (
    <div style={{ marginBottom: SPACE.sm }}>
      <FindingList findings={findings} />
      {!readOnly && (
        <div style={{ display: "flex", alignItems: "center", gap: SPACE.xs, marginTop: SPACE.xs }}>
          <label htmlFor={id} style={{ fontSize: TYPE.caption, color: K.muted, flexShrink: 0 }}>
            {t("titleLabel", prefix.trim())}
          </label>
          <Input id={id} value={title} invalid={title.trim() === ""} maxLength={200}
            onChange={(e) => onTitle(e.target.value)} style={{ flex: 1, minWidth: 0 }} />
        </div>
      )}
    </div>
  );
}

function DayCard({ ws, day, value, title, edited, readOnly, onEdit, onTitle, onUndo }: {
  ws: ReviewWorkspace; day: ReviewDay; value: string; title: string; edited: boolean; readOnly: boolean;
  onEdit: (v: string) => void; onTitle: (v: string) => void; onUndo: () => void;
}) {
  const t = useT(D);
  const id = useId();
  const found = dayFindings(ws.findings, day.index);
  const inHeading = headingFindings(ws.findings, day.index);
  const label = t("dayLabel", day.day, day.last_day);
  const sources = sourceFor(ws.source_days, day);
  return (
    <section
      aria-labelledby={`${id}-h`}
      style={{ border: `1px solid ${K.line}`, borderRadius: 8, background: K.card, padding: SPACE.md }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap", marginBottom: SPACE.sm }}>
        <Badge tone={toneOf([...inHeading, ...found])} style={{ flexShrink: 0 }}>
          {t("dayToFix", label, inHeading.length + found.length)}
        </Badge>
        <h4 id={`${id}-h`} aria-label={`${day.heading} (${t("headingLocked")})`}
          style={{ margin: 0, fontSize: TYPE.small, color: K.ink, fontWeight: 700, minWidth: 0 }}>
          <span aria-hidden title={t("headingLocked")}
            style={{ display: "inline-flex", verticalAlign: "-1px", marginRight: SPACE.xs, color: K.muted }}>
            <Lock size={11} />
          </span>
          <HeadingText text={day.heading} findings={inHeading} />
        </h4>
        {edited && <Badge tone="accent">{t("edited")}</Badge>}
        <div style={{ flex: 1 }} />
        {edited && !readOnly && (
          <Button variant="ghost" size="sm" onClick={onUndo}>
            <RotateCcw size={12} /> {t("undo")}
          </Button>
        )}
      </div>
      <HeadingEdit id={`${id}-t`} prefix={day.heading_prefix} title={title} findings={inHeading} readOnly={readOnly}
        onTitle={onTitle} />
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 300px), 1fr))", gap: SPACE.md }}>
        <div style={{ minWidth: 0 }}>
          <HighlightedText text={day.body} findings={found} facts={day.source_facts ?? []} />
          {(day.source_facts ?? []).length > 0 && (
            <p style={{ fontSize: TYPE.caption, color: K.muted, margin: `${SPACE.xs} 0 0` }}>{t("factLegend")}</p>
          )}
          <FindingList findings={found} />
          <label htmlFor={`${id}-b`} style={{ display: "block", fontSize: TYPE.caption, color: K.muted, margin: `${SPACE.sm} 0 ${SPACE["2xs"]}` }}>
            {t("bodyLabel", label)}
          </label>
          <Textarea
            id={`${id}-b`}
            value={value}
            readOnly={readOnly}
            onChange={(e) => onEdit(e.target.value)}
            rows={Math.min(14, Math.max(4, value.split("\n").length + 1))}
            style={{ fontFamily: sans, fontSize: TYPE.small, lineHeight: 1.6 }}
          />
        </div>
        <details style={{ minWidth: 0 }}>
          <summary style={{ cursor: "pointer", fontSize: TYPE.caption, color: K.muted, fontWeight: 600 }}>
            {t("sourceDay")}
          </summary>
          {sources.length ? (
            sources.map((s) => (
              <pre
                key={s.day}
                style={{
                  margin: `${SPACE.xs} 0 0`, fontFamily: mono, fontSize: TYPE.caption, color: K.body, whiteSpace: "pre-wrap",
                  padding: SPACE.sm, borderRadius: 6, background: K.bg, border: `1px solid ${K.line}`,
                }}
              >
                {t("dayLabel", s.day, s.last_day)}: {s.text}
              </pre>
            ))
          ) : (
            <p style={{ fontSize: TYPE.caption, color: K.muted, margin: `${SPACE.xs} 0 0` }}>{t("sourceMissing")}</p>
          )}
        </details>
      </div>
    </section>
  );
}

/** The text before the first day heading, or the whole itinerary when no day heading can be read (or it is empty). */
function PreambleCard({ ws, value, edited, readOnly, onEdit, onUndo }: {
  ws: ReviewWorkspace; value: string; edited: boolean; readOnly: boolean;
  onEdit: (v: string) => void; onUndo: () => void;
}) {
  const t = useT(D);
  const id = useId();
  const whole = ws.days.length === 0;
  const found = preambleFindings(ws.findings);
  return (
    <section
      aria-labelledby={`${id}-h`}
      style={{ border: `1px solid ${K.line}`, borderRadius: 8, background: K.card, padding: SPACE.md }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap", marginBottom: SPACE.xs }}>
        <Badge tone={toneOf(found)}>{whole ? t("wholeTitle") : t("preambleTitle")}</Badge>
        <h4 id={`${id}-h`} style={{ margin: 0, fontSize: TYPE.small, color: K.ink, fontWeight: 700 }}>
          {whole ? t("wholeLabel") : t("preambleLabel")}
        </h4>
        {edited && <Badge tone="accent">{t("edited")}</Badge>}
        <div style={{ flex: 1 }} />
        {edited && !readOnly && (
          <Button variant="ghost" size="sm" onClick={onUndo}>
            <RotateCcw size={12} /> {t("undo")}
          </Button>
        )}
      </div>
      <p style={{ fontSize: TYPE.caption, color: K.muted, margin: `0 0 ${SPACE.sm}` }}>
        {whole ? t("wholeHelp") : t("preambleHelp")}
      </p>
      {ws.preamble.trim() !== "" && <HighlightedText text={ws.preamble} findings={found} />}
      <FindingList findings={found} />
      <label htmlFor={`${id}-b`} style={{ display: "block", fontSize: TYPE.caption, color: K.muted, margin: `${SPACE.sm} 0 ${SPACE["2xs"]}` }}>
        {whole ? t("wholeLabel") : t("preambleLabel")}
      </label>
      <Textarea
        id={`${id}-b`}
        value={value}
        readOnly={readOnly}
        onChange={(e) => onEdit(e.target.value)}
        rows={Math.min(whole ? 20 : 10, Math.max(4, value.split("\n").length + 1))}
        style={{ fontFamily: sans, fontSize: TYPE.small, lineHeight: 1.6 }}
      />
    </section>
  );
}

export function ReviewDays({ ws, edits, titles = {}, readOnly, onEdit, onTitle, onUndo }: {
  ws: ReviewWorkspace;
  edits: Record<number, string>;
  /** Edited day titles ({day index: title}); the "Day N — " prefix stays as it is. */
  titles?: Record<number, string>;
  readOnly: boolean;
  onEdit: (index: number, body: string) => void;
  onTitle?: (index: number, title: string) => void;
  onUndo: (index: number) => void;
}) {
  const t = useT(D);
  const [showAll, setShowAll] = useState(false);
  const edited = new Set([...Object.keys(edits), ...Object.keys(titles)].map(Number));
  const days = visibleDays(ws.days, showAll, edited);
  const whole = tourFindings(ws.findings);
  const preamble = showPreamble(ws, edits);
  return (
    <div>
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap", marginBottom: SPACE.xs }}>
        <span style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em", color: K.neutralFg }}>
          {t("daysTitle")}
        </span>
        <div style={{ flex: 1 }} />
        {ws.days.length > 0 && (
          <Button variant="ghost" size="sm" aria-pressed={showAll} onClick={() => setShowAll((v) => !v)}>
            {showAll ? t("showFlagged") : t("showAll", ws.days.length)}
          </Button>
        )}
      </div>
      <p style={{ fontSize: TYPE.caption, color: K.muted, margin: `0 0 ${SPACE.sm}` }}>{t("daysHelp")}</p>
      {whole.length > 0 && (
        <div style={{ marginBottom: SPACE.md }}>
          <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.ink }}>{t("tourIssues")}</div>
          <FindingList findings={whole} />
        </div>
      )}
      {preamble && (
        <div style={{ marginBottom: SPACE.md }}>
          <PreambleCard
            ws={ws}
            value={edits[PREAMBLE] ?? ws.preamble}
            edited={PREAMBLE in edits}
            readOnly={readOnly}
            onEdit={(v) => onEdit(PREAMBLE, v)}
            onUndo={() => onUndo(PREAMBLE)}
          />
        </div>
      )}
      {ws.days.length === 0 ? null : days.length === 0 ? (
        <p style={{ fontSize: TYPE.caption, color: K.success, margin: 0 }}>{t("noDayToFix")}</p>
      ) : (
        <div style={{ display: "grid", gap: SPACE.md }}>
          {days.map((d) => (
            <DayCard
              key={d.index}
              ws={ws}
              day={d}
              value={edits[d.index] ?? d.body}
              title={titles[d.index] ?? headingTitle(d)}
              edited={edited.has(d.index)}
              readOnly={readOnly}
              onEdit={(v) => onEdit(d.index, v)}
              onTitle={(v) => onTitle?.(d.index, v)}
              onUndo={() => onUndo(d.index)}
            />
          ))}
        </div>
      )}
    </div>
  );
}
