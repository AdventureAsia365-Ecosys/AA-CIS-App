"use client";
// app/admin/upload/useDecisions.ts — AA-1491: sends the decisions of Duplicate Review, one request per row (each its own
// transaction on the server), and keeps the result of every row. A row that fails never stops the others.

import { useState } from "react";
import { useT, useToast } from "../../_kit";
import { DR } from "./DuplicateReview.messages";
import type { MergeChoice } from "./MergePanel";
import { UP } from "./messages";
import type { RowResult } from "./reviewRows";
import { keepCurrentMerge, sendDecision } from "./sendDecision";
import { bringsTour, type Decision, type StagingItem } from "./stagingDecisions";

export interface Order { item: StagingItem; decision: Decision; merge?: MergeChoice; reason?: string }

export function useDecisions(onTour: () => void) {
  const t = useT(UP);
  const d = useT(DR);
  const toast = useToast();
  const [results, setResults] = useState<Record<string, RowResult>>({});
  const [progress, setProgress] = useState<{ done: number; all: number } | null>(null);

  /** `reason` (a bulk merge): the choices of the row are read first, and every one keeps the tour's value. */
  async function sendOne({ item, decision, merge, reason }: Order): Promise<RowResult> {
    const handMade = t("handMadeMatch");
    const choice = reason ? await keepCurrentMerge(item, reason, handMade, d("failedPlain")) : { merge };
    if (choice.failure) return { ok: false, decision, text: choice.failure };
    const sent = await sendDecision(item, decision, choice.merge, handMade);
    if (sent.notice) toast.info(sent.notice, 0);
    if (sent.ok && bringsTour(decision)) onTour();
    return { ok: sent.ok, decision, text: sent.ok ? undefined : sent.failure ?? d("failedPlain") };
  }

  /** The ids of the rows that were not done. */
  async function send(orders: Order[]): Promise<string[]> {
    const failed: string[] = [];
    setProgress({ done: 0, all: orders.length });
    for (const [i, order] of orders.entries()) {
      const result = await sendOne(order);
      if (!result.ok) failed.push(order.item.staging_id);
      setResults((prev) => ({ ...prev, [order.item.staging_id]: result }));
      setProgress({ done: i + 1, all: orders.length });
    }
    setProgress(null);
    return failed;
  }

  const submitted = Object.fromEntries(Object.entries(results).map(([id, r]) => [id, r.ok]));
  return { results, submitted, progress, send };
}
