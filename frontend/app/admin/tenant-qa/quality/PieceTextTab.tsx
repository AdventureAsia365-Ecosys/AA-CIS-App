"use client";
// app/admin/tenant-qa/quality/PieceTextTab.tsx — AA-1309: the drawer's Text tab: the final text with every flagged
// sentence highlighted, the sentences a person can cut or rewrite, the admin edits and the human label.

import { can } from "@/lib/rbac";
import { Badge, K, SPACE, TYPE, useAdminIdentity, useT } from "../../../_kit";
import type { ReportUnsaved } from "../../_components/useUnsavedParts";
import { D } from "./drawer.messages";
import { PieceLabelSection } from "./PieceLabel";
import { DrawerSection } from "./pieceParts";
import { AdminEdits, FlaggedSentences } from "./SentenceActions";
import { markSeverity } from "@/lib/gateSeverity";
import { codePointIndex, type Highlight, type PieceDetail } from "./shared";
import { useCqText } from "./useCqText";
import { W } from "./workspace.messages";

/** The text split into plain and highlighted runs (overlaps keep the first highlight). Backend
 *  offsets are code points; `at` maps them to JS string (UTF-16) indices. A click on a highlight
 *  scrolls to its row in the flagged-sentence list. */
function HighlightedText({ text, highlights, label }: { text: string; highlights: Highlight[]; label: string }) {
  const { gateLabel, severityLabel } = useCqText();
  const runs: React.ReactNode[] = [];
  const at = codePointIndex(text);
  let pos = 0;
  highlights.forEach((h, i) => {
    const start = at(h.start), end = at(h.end);
    if (start < pos) return;
    if (start > pos) runs.push(<span key={`t${i}`}>{text.slice(pos, start)}</span>);
    // AA-924 — the finding's own severity: a warn stock phrase inside a blocking F2_lexicon entry is amber
    const block = markSeverity(h) === "block";
    runs.push(
      <mark key={`h${i}`} data-severity={block ? "block" : "warn"}
            title={`${severityLabel(block ? "block" : "warn")} · ${gateLabel(h.gate)} (${h.source ?? h.gate}): ${h.problem}`}
            onClick={() => document.getElementById(`hl-${h.key}`)?.scrollIntoView({ behavior: "smooth", block: "center" })}
            style={{ background: block ? K.dangerSoft : K.amberSoft, color: K.ink, borderBottom: `2px solid ${block ? K.danger : K.amber}`, padding: `0 ${SPACE["2xs"]}`, cursor: "pointer" }}>
        {text.slice(start, end)}
      </mark>,
    );
    pos = end;
  });
  if (pos < text.length) runs.push(<span key="end">{text.slice(pos)}</span>);
  return (
    <div tabIndex={0} role="region" aria-label={label} style={{ whiteSpace: "pre-wrap", fontSize: TYPE.small, lineHeight: 1.65, color: K.body, background: K.card, border: `1px solid ${K.line}`, borderRadius: 10, padding: `${SPACE.md} ${SPACE.md}`, maxHeight: 460, overflow: "auto" }}>
      {runs}
    </div>
  );
}

export function PieceTextTab({ piece: p, onUnsaved }: { piece: PieceDetail; onUnsaved: ReportUnsaved }) {
  const t = useT(D);
  const w = useT(W);
  const { severityLabel } = useCqText();
  // AA-1035: labels are quality.write's (customer_success reads its book's pieces without them)
  const canLabel = can(useAdminIdentity().role, "quality.write");
  return (
    <>
      <DrawerSection title={t("textSection", p.highlights.length)}>
        {/* S241 UI verify — alignItems flex-start: with the default `stretch` the two pills grew
            to the height of the 3-line helper text at 390 (~50px tall). */}
        <div style={{ display: "flex", alignItems: "flex-start", gap: SPACE.sm, marginBottom: SPACE.xs, fontSize: TYPE.caption, color: K.muted }}>
          <span style={{ flexShrink: 0, display: "inline-flex" }}><Badge tone="danger" dot={false}>{severityLabel("block")}</Badge></span>
          <span style={{ flexShrink: 0, display: "inline-flex" }}><Badge tone="warning" dot={false}>{severityLabel("warn")}</Badge></span>
          <span style={{ minWidth: 0 }}>{t("severityHelp")}</span>
        </div>
        <HighlightedText label={w("tabText")} text={p.content_text || ""} highlights={p.highlights} />
        {p.channel === "blog" && (
          <div style={{ fontSize: TYPE.caption, marginTop: SPACE.sm, color: K.body }}>
            <div><b>{t("seoTitle")}</b> ({(p.seo_title || "").length}): {p.seo_title || "—"}</div>
            <div><b>{t("meta")}</b> ({(p.meta_description || "").length}): {p.meta_description || "—"}</div>
          </div>
        )}
      </DrawerSection>

      <DrawerSection title={t("flaggedSentences", p.flagged_sentences.length)}>
        <FlaggedSentences piece={p} onUnsaved={onUnsaved} />
      </DrawerSection>

      {p.admin_edits.length > 0 && (
        <DrawerSection title={t("adminEdits", p.admin_edits.length)}>
          <AdminEdits edits={p.admin_edits} owner={{ kind: "pieces", id: p.piece_id, queryKey: ["cq-piece", p.piece_id] }} />
        </DrawerSection>
      )}

      {canLabel && <DrawerSection title={t("labelSection")}><PieceLabelSection piece={p} onUnsaved={onUnsaved} /></DrawerSection>}
    </>
  );
}
