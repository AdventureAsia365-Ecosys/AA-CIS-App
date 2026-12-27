"use client";
// app/admin/review/useRowDecisions.ts — AA-1304: Approve and Reject of one waiting review (moved out of
// page.tsx), so the Review Queue and the tour workspace send the same two calls and say the same words. What is read
// again after a decision is the page's own (onApproved with the API's answer, onRejected); onRefused gets the API's message.

import { useMutation } from "@tanstack/react-query";
import { useT, useToast } from "../../_kit";
import type { ReasonCode } from "@/lib/writingReasons";
import { M } from "./messages";
import { approveReview, rejectReview, type ApproveResult } from "./reviewApi";

export function useRowDecisions({ onApproved, onRejected, onRefused }: {
  onApproved: (r: ApproveResult) => void; onRejected: () => void; onRefused?: (message: string) => void;
}) {
  const toast = useToast();
  const t = useT(M);
  const refused = (e: unknown, fallback: string) => {
    const message = e instanceof Error ? e.message : fallback;
    toast.error(message);
    onRefused?.(message);
  };
  const approveM = useMutation({
    mutationFn: approveReview,
    onSuccess: (r) => {
      // The approval is saved even when the publish after it failed: then nothing went live.
      if (r.exported === true) toast.success(t("approved"));
      else toast.error(t("approvedNotLive"));
      onApproved(r);
    },
    onError: (e) => refused(e, t("approveFailed")),
  });
  const rejectM = useMutation({
    mutationFn: ({ id, reason, note }: { id: string; reason: ReasonCode; note?: string }) => rejectReview(id, reason, note),
    onSuccess: () => {
      toast.success(t("rejected"));
      onRejected();
    },
    onError: (e) => refused(e, t("rejectFailed")),
  });
  return { approveM, rejectM };
}
