"use client";
// app/admin/review/useSentenceCut.ts — AA-1428: "Remove this sentence". The server plans the cut on the text in the
// editor and writes nothing; the person reads before / after, ticks the other places, and "Put into the text" changes
// the edits of the page only. "Save draft" then stores everything in one save. Several sentences can go before that save:
// every removal is remembered, with what it leaves to edit by hand. Undo takes back the newest one whose text nobody
// typed in since; one that was taken back in the text itself ("Undo changes" of the day) is forgotten. The focus goes
// back to the button that opened the preview, and after the last Undo to the text that is back.

import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useT, useToast } from "../../_kit";
import { planSentenceCut } from "./reviewApi";
import { useBoxName } from "./SentenceCutDialog";
import { C } from "./sentenceCut.messages";
import type { useFindingNav } from "./useFindingNav";
import type { WorkspaceEdits } from "./useWorkspaceEdits";
import type { ReviewFinding, ReviewWorkspace } from "@/lib/reviewDays";
import {
  cutNotes, editorFields, inText, openBoxes, openTodos, placeNow, putBack, putSlots, undoable, type Applied, type CutChange, type CutPlace, type CutPlan,
  type Todo,
} from "@/lib/sentenceCut";

type Ask = { n: number; place: CutPlace; sentence: string; fields: Record<string, unknown> };

const todoOf = (plan: CutPlan, byHand: Set<string>): Todo[] => [
  ...plan.results.flatMap((r) => [...r.half, ...r.leaning.map((l) => l.text)].map((words) => ({ place: r, words }))),
  ...plan.changes.filter((c: CutChange) => byHand.has(c.id) && !c.ticked).map((c) => ({ place: c, words: c.old })),
];

export function useSentenceCut(ws: ReviewWorkspace, ed: WorkspaceEdits, goTo: ReturnType<typeof useFindingNav>["goTo"]) {
  const t = useT(C);
  const toast = useToast();
  const name = useBoxName();
  const [count, setCount] = useState(0);       // one plan per opening: the text may have changed in between
  const [ask, setAsk] = useState<Ask | null>(null);
  const [take, setTake] = useState<string[] | null>(null);
  const [applied, setApplied] = useState<Applied[]>([]);
  const opener = useRef<HTMLElement | null>(null);
  const left = applied.filter((a) => inText(ws, ed.all, a));
  if (left.length < applied.length) setApplied(left);        // state adjusted during render, no effect
  const plan = useQuery({
    queryKey: ["sentence-cut", ws.review_id, ask?.n, take],
    queryFn: () => planSentenceCut(ws.review_id, ask!.place, ask!.sentence, ask!.fields, take),
    // a tick keeps the preview on screen until the new one is there; another sentence never shows the last one's
    enabled: ask !== null, retry: false, gcTime: 0,
    placeholderData: (last, q) => (q?.queryKey[2] === ask?.n ? last : undefined),
  });

  function open(f: ReviewFinding) {
    opener.current = document.activeElement as HTMLElement | null;
    setTake(null);
    setCount((n) => n + 1);
    setAsk({ n: count, place: placeNow(ed.all, f), sentence: f.check!.sentence, fields: editorFields(ws, ed.all) });
  }

  function close() {
    opener.current?.focus({ preventScroll: true });
    setAsk(null);
  }

  function apply(byHand: Set<string>) {
    const p = plan.data;
    if (!p) return;
    const next = putSlots(ws, ed.all, p.results);
    if (!next) {
      toast.error(t("changed"));
      return;
    }
    setApplied((list) => [...list, { before: ed.all, after: next, results: p.results, todo: todoOf(p, byHand), cuts: cutNotes(p) }]);
    ed.replaceAll(next);
    setAsk(null);
  }

  function undo() {
    const i = undoable(ws, ed.all, left);
    if (i < 0) {
      toast.error(t("undoLate"));
      return;
    }
    const back = openBoxes(ws, ed.all, left[i]);
    ed.replaceAll(putBack(ed.all, left[i].before, back));
    setApplied(left.filter((_, n) => n !== i));
    if (i < left.length - 1) toast.info(t("undoEarlier", [...new Set(back.map(name))].join(", ")));
    if (left.length === 1) goTo(back[0]);                    // the banner goes; with more removals it takes the focus
  }

  // a tick shows at once; the preview (and a refusal of that cut) follows with the server's answer
  const ticked = plan.isFetching && take ? take : (plan.data?.changes ?? []).filter((c) => c.ticked).map((c) => c.id);

  return {
    open, plan, ticked, asking: ask !== null, close, apply, undo, goTo,
    /** How many removals are in the text and not saved, and every place they leave to edit by hand. */
    removed: left.length, todo: openTodos(ws, ed.all, left),
    /** The sentences the removals in the text took out: the draft save names them in its audit row. */
    cuts: left.flatMap((a) => a.cuts ?? []),
    /** The draft is saved: the removals are in it, nothing to undo or name again. */
    saved: () => setApplied([]),
    /** The text the plan was made on. */
    fields: ask?.fields ?? {},
    tick: (id: string, on: boolean) => setTake(on ? [...ticked, id] : ticked.filter((x) => x !== id)),
  };
}

export type SentenceCut = ReturnType<typeof useSentenceCut>;
