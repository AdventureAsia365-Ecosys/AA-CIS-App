"use client";
// app/admin/review/useReviewActions.ts — AA-1376 / AA-1377: the save / publish / checks actions of one review
// workspace with their busy state (moved out of the old drawer editor unchanged: PUT draft, POST publish on a person's
// confirmation, or the checks of the saved copy then the checked publish when that setting is off). After a publish
// the page shows its published state (onPublished) and never reloads the closed review into the editable form.

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, useT, useToast } from "../../_kit";
import { D } from "./days.messages";
import { fetchReviewFindings, pollJob, publishCheckedDraft, publishReview, saveReviewDraft, startRevalidate } from "./reviewApi";
import type { ReviewWorkspace } from "@/lib/reviewDays";
import type { CutNote } from "@/lib/sentenceCut";

export type Busy = "save" | "publish" | "checks" | null;

export function useReviewActions(ws: ReviewWorkspace, onChanged: () => Promise<void>, queryKey: readonly unknown[],
  onPublished: () => Promise<void>, onRefused?: (message: string) => void) {
  const t = useT(D);
  const toast = useToast();
  const qc = useQueryClient();
  const [busy, setBusy] = useState<Busy>(null);
  const [checks, setChecks] = useState<boolean | null>(null);
  const fail = (e: unknown, fallback: string) => toast.error(e instanceof Error ? e.message : fallback);

  /** AA-1428: `onStale` handles a save that met another person's (409 stale_fields: nothing was saved). */
  async function save(fields: Record<string, unknown>, reason: string, shas?: Record<string, string>,
    onStale?: (e: ApiError) => Promise<void>, cuts?: CutNote[]): Promise<boolean> {
    setBusy("save");
    try {
      await saveReviewDraft(ws.tour_id, ws.version.version_num, fields, reason, shas, cuts);
      toast.success(t("saved"));
      await onChanged();
      return true;
    } catch (e) {
      if (onStale && e instanceof ApiError && e.code === "stale_fields") {
        await onStale(e).catch((x) => fail(x, t("saveFailed")));
        return false;
      }
      fail(e, t("saveFailed"));
      return false;
    } finally {
      setBusy(null);
    }
  }

  async function publish(ticked: Set<string>): Promise<boolean> {
    setBusy("publish");
    let ok = false;
    try {
      await (ws.human_attest_publish ? publishReview(ws.review_id, ws.text_sha, [...ticked]) : publishCheckedDraft(ws.tour_id));
      toast.success(t("published"));
      qc.removeQueries({ queryKey });
      ok = true;
    } catch (e) {
      fail(e, t("publishFailed"));
      onRefused?.(e instanceof Error ? e.message : t("publishFailed"));   // AA-1304: the tour workspace keeps the words
    } finally {
      setBusy(null);
    }
    // Published: the review is closed now (superseded), so it is not reloaded into the editable form; the page shows
    // the published state instead. Refused: reload, the review or the draft may have moved on.
    await (ok ? onPublished() : onChanged());
    return ok;
  }

  async function runChecks(draftId: string) {
    setBusy("checks");
    try {
      const { job_id } = await startRevalidate(ws.tour_id, draftId, () => t("checksError"));
      const outcome = await pollJob(job_id);
      const after = await fetchReviewFindings(ws.review_id);
      const passed = outcome === "succeeded" && after.draft?.checks_passed === true;
      setChecks(passed);
      if (passed) toast.success(t("checksPassed"));
      else toast.error(t("checksFailed"));
    } catch (e) {
      fail(e, t("checksError"));
    } finally {
      setBusy(null);
    }
  }

  return { busy, checks, save, publish, runChecks };
}
