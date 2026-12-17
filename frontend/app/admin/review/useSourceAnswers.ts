"use client";
// app/admin/review/useSourceAnswers.ts — AA-1428: the reviewer's answers about the doubtful sentences of one review.
// An answer is stored on the server first (an error leaves the card as it is), then only its own row changes in the
// loaded review (lib/sourceCheck.applyAnswer): no reload, so typing that is not saved yet survives, also when another
// person saved the same review in between. Another person's answer is never replaced without asking: the API names them
// (409 other_answer) and the page asks.

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, useFormat, useT, useToast, type ConfirmAnswer, type ConfirmContent } from "../../_kit";
import { labelReviewClaim, type AnswerBody } from "./reviewApi";
import { S } from "./sourceCheck.messages";
import type { useFindingNav } from "./useFindingNav";
import type { ReviewFinding, ReviewWorkspace, SentenceAnswer, SourcePassage } from "@/lib/reviewDays";
import { answersWhole, applyAnswer, ridingOf } from "@/lib/sourceCheck";

/** What a source-check card needs from the page. */
export type SourceActions = {
  /** May this person answer (the review is open and the role holds it)? */
  canAnswer: boolean;
  /** The sentence whose answer is being stored. */
  busy: string | null;
  /** The sentence answered last: its row takes the focus when it changes shape. */
  last: string | null;
  /** `keys`: every checked piece of the sentence (`check.subject_keys`). */
  answer: (keys: string[], body: AnswerBody) => Promise<boolean>;
  /** Opens the whole source, at a passage when there is one. */
  openSource: (at: SourcePassage["at"]) => void;
  /** May this person edit the text, and the preview of removing the sentence. */
  canRemove: boolean;
  onRemove: (f: ReviewFinding) => void;
  /** Goes to the elephant riding finding on the same words. */
  goToRiding: (f: ReviewFinding) => void;
};

const otherAnswer = (e: unknown): SentenceAnswer | null =>
  e instanceof ApiError && e.code === "other_answer" ? (e.detail as { answer: SentenceAnswer }).answer : null;

export function useSourceAnswers({ ws, queryKey, dirty, confirm, canAnswer, canRemove, nav, onRemove }: {
  ws: ReviewWorkspace; queryKey: readonly unknown[]; dirty: boolean; canAnswer: boolean;
  canRemove: boolean; onRemove: SourceActions["onRemove"];
  confirm: (c: ConfirmContent) => Promise<ConfirmAnswer>; nav: Pick<ReturnType<typeof useFindingNav>, "keyOf" | "select">;
}) {
  const t = useT(S);
  const toast = useToast();
  const qc = useQueryClient();
  const { formatDate } = useFormat();
  const [busy, setBusy] = useState<string | null>(null);
  const [last, setLast] = useState<string | null>(null);
  const [panel, setPanel] = useState<{ at: SourcePassage["at"] } | null>(null);

  async function replaceIt(other: SentenceAnswer): Promise<boolean> {
    const [who, when] = [other.by_name ?? t("someone"), formatDate(other.at)];
    return !!await confirm({
      title: t("otherTitle"), body: other.kind === "kept" ? t("otherKept", who, when) : t("otherMarked", who, when),
      confirmLabel: t("otherConfirm"), cancelLabel: t("otherCancel"),
    });
  }

  async function store(keys: string[], body: AnswerBody) {
    try {
      return await labelReviewClaim(ws.review_id, keys, body);
    } catch (e) {
      const other = otherAnswer(e);
      if (!other) throw e;
      return await replaceIt(other) ? await labelReviewClaim(ws.review_id, keys, body, true) : null;
    }
  }

  async function answer(keys: string[], body: AnswerBody): Promise<boolean> {
    setBusy(keys[0]);
    try {
      const out = await store(keys, body);
      if (!out) return false;
      setLast(keys[0]);
      qc.setQueryData<ReviewWorkspace>(queryKey, (now) => (now ? applyAnswer(now, keys, out.answer) : now));
      // an answer of the "Source check" tab about a sentence without a card, or about one piece of a sentence: read the
      // review again, never over typing
      if (!answersWhole(ws, keys) && !dirty) await qc.invalidateQueries({ queryKey });
      return true;
    } catch {
      toast.error(t("failed"));
      return false;
    } finally {
      setBusy(null);
    }
  }

  const source: SourceActions = {
    canAnswer, busy, last, answer, canRemove, onRemove, openSource: (at) => setPanel({ at }),
    goToRiding: (f) => {
      const key = nav.keyOf.get(ridingOf(ws, f) ?? f);
      if (key) nav.select(key, true);
    },
  };
  return { source, panel, closePanel: () => setPanel(null) };
}
