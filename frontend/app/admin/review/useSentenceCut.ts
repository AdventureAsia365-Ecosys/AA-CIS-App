"use client";
// app/admin/review/useSentenceCut.ts — AA-1428: "Remove this sentence". The server plans the cut on the text in the
// editor and writes nothing; the person reads before / after, ticks the other places, and "Put into the text" changes
// the edits of the page only. "Save draft" then stores everything in one save. Several sentences can go before that save:
// every removal is remembered, with what it leaves to edit by hand. Undo takes back the newest one whose text nobody
// typed in since.

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useT, useToast } from "../../_kit";
import { planSentenceCut } from "./reviewApi";
import { useBoxName } from "./SentenceCutDialog";
import { C } from "./sentenceCut.messages";
import type { useFindingNav } from "./useFindingNav";
import type { WorkspaceEdits } from "./useWorkspaceEdits";
import type { ReviewFinding, ReviewWorkspace } from "@/lib/reviewDays";
import {
  editorFields, openTodos, placeNow, putBack, putSlots, undoable, type Applied, type CutChange, type CutPlace, type CutPlan,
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
    setApplied((list) => [...list, { before: ed.all, after: next, results: p.results, todo: todoOf(p, byHand) }]);
    ed.replaceAll(next);
    setAsk(null);
  }

  function undo() {
    const i = undoable(ws, ed.all, applied);
    if (i < 0) {
      toast.error(t("undoLate"));
      return;
    }
    ed.replaceAll(putBack(ed.all, applied[i].before, applied[i].results));
    setApplied(applied.filter((_, n) => n !== i));
    if (i < applied.length - 1) toast.info(t("undoEarlier", [...new Set(applied[i].results.map(name))].join(", ")));
  }

  // a tick shows at once; the preview (and a refusal of that cut) follows with the server's answer
  const ticked = plan.isFetching && take ? take : (plan.data?.changes ?? []).filter((c) => c.ticked).map((c) => c.id);

  return {
    open, plan, ticked, asking: ask !== null, close: () => setAsk(null), apply, undo, goTo,
    /** How many removals are in the text and not saved, and every place they leave to edit by hand. */
    removed: applied.length, todo: openTodos(ws, ed.all, applied),
    tick: (id: string, on: boolean) => setTake(on ? [...ticked, id] : ticked.filter((x) => x !== id)),
  };
}

export type SentenceCut = ReturnType<typeof useSentenceCut>;
