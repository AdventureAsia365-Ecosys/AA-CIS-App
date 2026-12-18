"use client";
// app/admin/review/SourcePanel.tsx — AA-1428: the whole source of a tour in the kit Drawer, every field and line as the
// supplier wrote it, opened at the passage a source-check card quotes (marked and focused, so a keyboard or a screen
// reader starts there too).

import { useEffect, useRef } from "react";
import { Drawer, K, RADIUS, SPACE, TYPE, sans, useT } from "../../_kit";
import { S, SF } from "./sourceCheck.messages";
import type { SourceField, SourcePassage } from "@/lib/reviewDays";

/** "Summary", "Day 3", "Before the first day": the name of a part of the source. */
export function useSourceName() {
  const t = useT(S);
  const field = useT(SF);
  return (p: { field: string; day: number | null }): string => {
    if (p.field === "itineraries" && p.day != null) return t("day", p.day);
    return p.field in SF.en ? field(p.field as keyof typeof SF.en) : p.field;
  };
}

function Marked({ text, at, markRef }: {
  text: string; at: { start: number; end: number } | null; markRef: React.RefObject<HTMLElement | null>;
}) {
  if (!at) return <>{text}</>;
  const chars = Array.from(text);
  const cut = (a: number, b?: number) => chars.slice(a, b).join("");
  return (
    <>
      {cut(0, at.start)}
      <mark ref={markRef} tabIndex={-1} style={{ background: K.infoSoft, color: K.ink, borderRadius: RADIUS.sm,
        boxShadow: `inset 0 -2px 0 ${K.info}` }}>{cut(at.start, at.end)}</mark>
      {cut(at.end)}
    </>
  );
}

function Part({ row, at, markRef, rest }: {
  row: SourceField; at: { start: number; end: number } | null; markRef: React.RefObject<HTMLElement | null>; rest: boolean;
}) {
  const t = useT(S);
  const name = useSourceName();
  const range = row.day != null && row.last_day != null && row.last_day > row.day ? `–${row.last_day}` : "";
  return (
    <section>
      <h3 style={{ margin: `0 0 ${SPACE.xs}`, fontSize: TYPE.small, fontWeight: 700, color: K.ink }}>
        {rest ? t("panelRest") : name(row) + range}
      </h3>
      <p style={{ margin: 0, fontFamily: sans, fontSize: TYPE.small, lineHeight: 1.7, color: K.body,
        whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
        <Marked text={row.text} at={at} markRef={markRef} />
      </p>
    </section>
  );
}

export function SourcePanel({ panel, onClose, rows = [] }: {
  /** Open at a passage (`at` null: at the top); null: closed. */
  panel: { at: SourcePassage["at"] } | null;
  onClose: () => void; rows?: SourceField[];
}) {
  const t = useT(S);
  const open = panel !== null;
  const at = panel?.at ?? null;
  const markRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (open) markRef.current?.scrollIntoView({ block: "center" });
  }, [open, at]);
  const hasDays = rows.some((r) => r.field === "itineraries" && r.day != null);
  return (
    <Drawer open={open} onClose={onClose} title={t("panelTitle")} width={640} initialFocusRef={markRef}
      testId="review-source-panel">
      <div style={{ display: "grid", gap: SPACE.xl }}>
        <p style={{ margin: 0, fontSize: TYPE.caption, color: K.muted }}>{t("panelHelp")}</p>
        {rows.map((row, i) => (
          <Part key={i} row={row} markRef={markRef} at={at && at.index === i ? at : null}
            rest={hasDays && row.field === "itineraries" && row.day == null} />
        ))}
      </div>
    </Drawer>
  );
}
