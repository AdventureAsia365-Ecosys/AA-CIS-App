"use client";
// app/admin/review/useWorkspaceEdits.ts — AA-1376 (S305 UX rework): the edit state of one review workspace (day
// bodies, day titles, the text before Day 1, the plain fields, the reason) and what is really changed: an edit equal
// to the stored text is not a change, so the save sends only real changes and the bar counts them.

import { useMemo, useState } from "react";
import { PREAMBLE, editedHeading, type ReviewWorkspace } from "@/lib/reviewDays";
import { PLAIN_FIELD_ORDER } from "@/lib/reviewWorkspace";
import type { Edits as CutEdits } from "@/lib/sentenceCut";
import { toDraft } from "./reviewModel";
import { useReasonRule } from "../_components/usePageLimits";

type Edits = Record<number, string>;

/** The stored text of an edit key (a day index, or PREAMBLE). */
function storedBody(ws: ReviewWorkspace, i: number): string | undefined {
  return i === PREAMBLE ? ws.preamble : ws.days.find((d) => d.index === i)?.body;
}

/** The day bodies and titles that differ from what is stored. */
export function changedOnly(ws: ReviewWorkspace, edits: Edits, titles: Edits): { bodies: Edits; heads: Edits } {
  const bodies: Edits = {};
  for (const [k, v] of Object.entries(edits)) {
    if (v !== storedBody(ws, Number(k))) bodies[Number(k)] = v;
  }
  const heads: Edits = {};
  for (const [k, v] of Object.entries(titles)) {
    const d = ws.days.find((x) => x.index === Number(k));
    if (d && editedHeading(d, v) !== d.heading) heads[d.index] = v;
  }
  return { bodies, heads };
}

function without(e: Edits, i: number): Edits {
  const next = { ...e };
  delete next[i];
  return next;
}

export function useWorkspaceEdits(ws: ReviewWorkspace, defaultReason: string) {
  const rule = useReasonRule();
  const original = useMemo(() => toDraft(ws.fields), [ws.fields]);
  const [plain, setPlain] = useState<Record<string, string>>(() => toDraft(ws.fields));
  const [edits, setEdits] = useState<Edits>({});
  const [titles, setTitles] = useState<Edits>({});
  const [reason, setReason] = useState<string>(() => ws.draft?.reason || defaultReason);
  const { bodies, heads } = changedOnly(ws, edits, titles);
  const changedPlain = PLAIN_FIELD_ORDER.filter((f) => (plain[f] ?? "") !== (original[f] ?? ""));
  const editedDays = new Set([...Object.keys(bodies), ...Object.keys(heads)].map(Number));
  const dirtyCount = editedDays.size + changedPlain.length;
  return {
    plain, edits, titles, all: { plain, edits, titles }, reason, bodies, heads, changedPlain, editedDays, dirtyCount,
    dirty: dirtyCount > 0,
    reasonOk: rule.ok(reason),
    setReason,
    /** AA-1428: every edit at once (a removed sentence put into the text, or taken back). */
    replaceAll: (e: CutEdits) => {
      setPlain(e.plain);
      setEdits(e.edits);
      setTitles(e.titles);
    },
    setPlainField: (f: string, v: string) => setPlain((d) => ({ ...d, [f]: v })),
    setBody: (i: number, v: string) => setEdits((e) => ({ ...e, [i]: v })),
    setTitle: (i: number, v: string) => setTitles((e) => ({ ...e, [i]: v })),
    undo: (i: number) => {
      setEdits((e) => without(e, i));
      setTitles((e) => without(e, i));
    },
  };
}

export type WorkspaceEdits = ReturnType<typeof useWorkspaceEdits>;
