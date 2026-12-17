"use client";
// app/admin/review/useSentenceCut.ts — AA-1428: "Remove this sentence". The server plans the cut on the text in the
// editor and writes nothing; the person reads before / after, ticks the other places, and "Put into the text" changes
// the edits of the page only. "Save draft" then stores everything in one save. Undo gives the text back, unless the
// person typed in it since.

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useT, useToast } from "../../_kit";
import { planSentenceCut } from "./reviewApi";
import { C } from "./sentenceCut.messages";
import type { useFindingNav } from "./useFindingNav";
import type { WorkspaceEdits } from "./useWorkspaceEdits";
import type { ReviewFinding, ReviewWorkspace } from "@/lib/reviewDays";
import {
  editorFields, placeNow, putBack, putSlots, untouched, type CutChange, type CutPlace, type CutPlan, type CutResult, type Edits,
} from "@/lib/sentenceCut";

/** A place the person still edits by hand after a cut, with the words to look at. */
export type Todo = { place: CutPlace; words: string };

export type Applied = { before: Edits; after: Edits; results: CutResult[]; todo: Todo[] };

type Ask = { n: number; place: CutPlace; sentence: string; fields: Record<string, unknown> };

const todoOf = (plan: CutPlan, byHand: Set<string>): Todo[] => [
  ...plan.results.flatMap((r) => r.leaning.map((l) => ({ place: r, words: l.text }))),
  ...plan.changes.filter((c: CutChange) => byHand.has(c.id) && !c.ticked).map((c) => ({ place: c, words: c.old })),
];

export function useSentenceCut(ws: ReviewWorkspace, ed: WorkspaceEdits, goTo: ReturnType<typeof useFindingNav>["goTo"]) {
  const t = useT(C);
  const toast = useToast();
  const [count, setCount] = useState(0);       // one plan per opening: the text may have changed in between
  const [ask, setAsk] = useState<Ask | null>(null);
  const [take, setTake] = useState<string[] | null>(null);
  const [applied, setApplied] = useState<Applied | null>(null);
  const plan = useQuery({
    queryKey: ["sentence-cut", ws.review_id, ask?.n, take],
    queryFn: () => planSentenceCut(ws.review_id, ask!.place, ask!.sentence, ask!.fields, take),
    // a tick keeps the preview on screen until the new one is there; another sentence never shows the last one's
    enabled: ask !== null, retry: false, gcTime: 0,
    placeholderData: (last, q) => (q?.queryKey[2] === ask?.n ? last : undefined),
  });

  function open(f: ReviewFinding) {
    setTake(null);
    setCount((n) => n + 1);
    setAsk({ n: count, place: placeNow(ed.all, f), sentence: f.check!.sentence, fields: editorFields(ws, ed.all) });
  }

  function apply(byHand: Set<string>) {
    const p = plan.data;
    if (!p) return;
    const next = putSlots(ws, ed.all, p.results);
    if (!next) {
      toast.error(t("changed"));
      return;
    }
    setApplied({ before: ed.all, after: next, results: p.results, todo: todoOf(p, byHand) });
    ed.replaceAll(next);
    setAsk(null);
  }

  function undo() {
    if (!applied) return;
    if (!untouched(ws, ed.all, applied.after, applied.results)) {
      toast.error(t("undoLate"));
      return;
    }
    ed.replaceAll(putBack(ed.all, applied.before, applied.results));
    setApplied(null);
  }

  // a tick shows at once; the preview (and a refusal of that cut) follows with the server's answer
  const ticked = plan.isFetching && take ? take : (plan.data?.changes ?? []).filter((c) => c.ticked).map((c) => c.id);

  return {
    open, plan, ticked, asking: ask !== null, close: () => setAsk(null), apply, applied, undo, goTo,
    tick: (id: string, on: boolean) => setTake(on ? [...ticked, id] : ticked.filter((x) => x !== id)),
  };
}

export type SentenceCut = ReturnType<typeof useSentenceCut>;
