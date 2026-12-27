"use client";
// app/admin/review/RegenerateModal.tsx
// AA-662 PR 2 + AA-719 — non-blocking regenerate.
//
// Change from the original: it NO LONGER awaits pollJob. run-tour-async returns 202 + job_id
// immediately (the pipeline runs async on the backend), so we enqueue, hand the tour id back to
// the page (which marks the row "regenerating" and lets react-query poll the queue), and close the
// modal right away. The screen never freezes.
//
// Supports a single tour (the row's Regenerate button) or a bulk set (DataTable "Regenerate
// selected"). AA-1024 A2 (ADR 0009 decision 5): no model tier pick any more: every regenerate runs on the s1_generate
// route (AI providers › Routing), the same model the rest of the pipeline uses; the API refuses a per-request model.
// AA-916 WM-07: a reason chip row (preselected from the rows' failure codes) — every started job sends its review id
// and the chip, so the regenerate is a writing signal too.

import { RotateCcw } from "lucide-react";
import { useState } from "react";
import { K, Button, Modal, useT, useToast, Spinner, SPACE, TYPE } from "../../_kit";
import { M } from "./messages";
import { startRegenerate } from "./reviewApi";
import { WritingReasonChips } from "../_components/WritingReasonChips";
import { commonReason, type ReasonCode } from "@/lib/writingReasons";
import type { ReviewItem } from "./reviewModel";

export function RegenerateModal({
  items,
  onClose,
  onEnqueued,
}: {
  // One or more rows to regenerate. The modal is open iff items.length > 0.
  items: ReviewItem[];
  onClose: () => void;
  // Called after every tour has been enqueued, with the ids that started (so the page can mark
  // their rows "regenerating" and begin polling).
  onEnqueued: (tourIds: string[], reviewIds: string[]) => void;
}) {
  const t = useT(M);
  const toast = useToast();
  const bulk = items.length > 1;
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // AA-916 — null = the preselection from the rows' codes (derived, so a new set of rows gets its own)
  const [reasonPick, setReasonPick] = useState<ReasonCode | null>(null);
  const suggested = commonReason(items.map((it) => it.codes));
  const reason = reasonPick ?? suggested;

  const canRun = !running && items.length > 0;

  async function run() {
    setRunning(true);
    setError(null);
    const startedTours: string[] = [];
    const startedReviews: string[] = [];
    const errors: string[] = [];
    for (const it of items) {
      try {
        await startRegenerate({
          tourId: it.raw.tour_id, reviewId: it.id, reasonCode: reason,
          failMessage: (s) => t("regenStartFailed", s), inProgressMessage: t("regenInProgress"),
        });
        startedTours.push(String(it.raw.tour_id));
        startedReviews.push(it.id);
      } catch (err) {
        errors.push(`${it.name}: ${err instanceof Error ? err.message : t("failed")}`);
      }
    }
    setRunning(false);
    if (startedTours.length > 0) {
      onEnqueued(startedTours, startedReviews);
    }
    if (errors.length > 0 && startedTours.length === 0) {
      // Nothing started — keep the modal open and show why.
      setError(errors.join("; "));
    } else {
      // Some started: the modal closes, so the tours that did not start are named in a toast.
      if (errors.length > 0) toast.error(errors.join("; "));
      onClose();
    }
  }

  const title = bulk ? t("regenMany", items.length) : t("regenOne");

  return (
    <Modal
      open={items.length > 0}
      onClose={() => {
        if (!running) onClose();
      }}
      title={title}
      footer={
        <>
          <Button variant="ghost" size="sm" onClick={onClose} disabled={running}>
            {t("cancel")}
          </Button>
          <Button variant="primary" size="sm" onClick={run} disabled={!canRun}>
            {running ? <Spinner size={12} color="currentColor" /> : <RotateCcw size={12} />} {t("regenerate")}
          </Button>
        </>
      }
    >
      <p style={{ fontSize: TYPE.small, color: K.body, lineHeight: 1.6, margin: `0 0 ${SPACE.sm}` }}>
        {t("costBefore")}<strong>{t("fullPipeline")}</strong>{t("costAfter")}
      </p>
      <p style={{ fontSize: TYPE.caption, color: K.muted, lineHeight: 1.6, margin: `0 0 ${SPACE.sm}` }}>
        {t("regenExplain")}
      </p>
      <p data-testid="regen-route-note" style={{ fontSize: TYPE.caption, color: K.muted, lineHeight: 1.6, margin: `0 0 ${SPACE.md}` }}>
        {t("regenRouteNote")}
      </p>

      {bulk ? (
        <ul style={{ margin: `0 0 ${SPACE.md}`, paddingLeft: SPACE.lg, fontSize: TYPE.caption, color: K.body, maxHeight: 160, overflow: "auto" }}>
          {items.map((it) => (
            <li key={it.id} style={{ marginBottom: SPACE["2xs"] }}>
              {it.name}
            </li>
          ))}
        </ul>
      ) : null}

      <div style={{ marginBottom: SPACE.md }}>
        <WritingReasonChips value={reason} suggested={suggested} disabled={running} onChange={setReasonPick}
                            label={bulk ? t("whyAll") : t("why")} />
      </div>

      {error && (
        <div
          style={{
            fontSize: TYPE.caption,
            padding: `${SPACE.sm} ${SPACE.md}`,
            borderRadius: 6,
            marginTop: SPACE.md,
            background: K.dangerSoft,
            color: K.danger,
          }}
        >
          {error}
        </div>
      )}
    </Modal>
  );
}
