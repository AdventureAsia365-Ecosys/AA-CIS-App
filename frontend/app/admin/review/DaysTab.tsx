"use client";
// app/admin/review/DaysTab.tsx — AA-1376 (S305 UX rework): the Days tab of the Review Queue workspace, first and
// default: a conflicting draft note, the findings about the whole itinerary, the automatic review's notes (folded),
// the staff AI notice, then the text before Day 1 (when there is any) and one DayEditor per flagged day ("Show all"
// opens the rest).

import { AiNotice, Button, K, RADIUS, SPACE, TYPE, useT } from "../../_kit";
import { DayEditor, FindingRows, PreambleEditor, type EditorLinks } from "./DayEditor";
import { D } from "./days.messages";
import { shownDays } from "./useFindingNav";
import type { WorkspaceEdits } from "./useWorkspaceEdits";
import { PREAMBLE, headingTitle, showPreamble, tourFindings, type ReviewWorkspace } from "@/lib/reviewDays";

function ConflictNote({ ws }: { ws: ReviewWorkspace }) {
  const td = useT(D);
  if (!ws.draft_conflict) return null;
  return (
    <div role="status" style={{ fontSize: TYPE.small, padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: RADIUS.md,
      background: K.amberSoft, color: K.ink }}>
      {td("draftConflict", ws.draft_conflict.version_num, ws.draft_conflict.base_version_num)}
    </div>
  );
}

function TourFindings({ ws, links }: { ws: ReviewWorkspace; links: EditorLinks }) {
  const td = useT(D);
  const list = tourFindings(ws.findings).map((finding) => ({ finding, key: links.keyOf.get(finding) ?? "", span: null, gone: false }));
  if (!list.length) return null;
  return (
    <section id="rv-tour" style={{ border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, background: K.card, padding: SPACE.lg }}>
      <h3 style={{ margin: 0, fontSize: TYPE.h3, color: K.ink }}>{td("tourIssues")}</h3>
      <FindingRows ws={ws} list={list} links={links} />
    </section>
  );
}

function Notes({ notes }: { notes: string[] }) {
  const td = useT(D);
  if (!notes.length) return null;
  return (
    <details style={{ fontSize: TYPE.small, color: K.body }}>
      <summary style={{ cursor: "pointer", fontWeight: 600, color: K.ink }}>{`${td("aiNotes")} (${notes.length})`}</summary>
      <ul style={{ margin: `${SPACE.xs} 0 0`, paddingLeft: SPACE.lg }}>
        {notes.map((n, i) => <li key={i} style={{ overflowWrap: "anywhere" }}>{n}</li>)}
      </ul>
    </details>
  );
}

function DaysToolbar({ count, showAll, readOnly, onToggle }: {
  count: number; showAll: boolean; readOnly: boolean; onToggle: () => void;
}) {
  const td = useT(D);
  return (
    <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap" }}>
      <p style={{ margin: 0, flex: "1 1 320px", fontSize: TYPE.caption, color: K.muted }}>
        {readOnly ? td("daysHelpRead") : `${td("daysHelpRead")} ${td("daysHelpEdit")}`}
      </p>
      {count > 0 && (
        <Button variant="ghost" size="sm" aria-pressed={showAll} onClick={onToggle}>
          {showAll ? td("showFlagged") : td("showAll", count)}
        </Button>
      )}
    </div>
  );
}

export function DaysTab({ ws, ed, readOnly, links, showAll, onToggleAll }: {
  ws: ReviewWorkspace; ed: WorkspaceEdits; readOnly: boolean; links: EditorLinks; showAll: boolean; onToggleAll: () => void;
}) {
  const td = useT(D);
  const days = shownDays(ws, showAll, ed.editedDays);
  return (
    <>
      <ConflictNote ws={ws} />
      <TourFindings ws={ws} links={links} />
      <Notes notes={ws.notes} />
      <AiNotice />
      <DaysToolbar count={ws.days.length} showAll={showAll} readOnly={readOnly} onToggle={onToggleAll} />
      {showPreamble(ws, ed.edits) && (
        <PreambleEditor ws={ws} value={ed.edits[PREAMBLE] ?? ws.preamble} edited={PREAMBLE in ed.bodies} readOnly={readOnly}
          links={links} onEdit={(v) => ed.setBody(PREAMBLE, v)} onUndo={() => ed.undo(PREAMBLE)} />
      )}
      {ws.days.length > 0 && days.length === 0 && (
        <p style={{ fontSize: TYPE.small, color: K.success, margin: 0 }}>{td("noDayToFix")}</p>
      )}
      {days.map((d) => (
        <DayEditor key={d.index} ws={ws} day={d} value={ed.edits[d.index] ?? d.body} title={ed.titles[d.index] ?? headingTitle(d)}
          edited={ed.editedDays.has(d.index)} readOnly={readOnly} links={links}
          onEdit={(v) => ed.setBody(d.index, v)} onTitle={(v) => ed.setTitle(d.index, v)} onUndo={() => ed.undo(d.index)} />
      ))}
    </>
  );
}
