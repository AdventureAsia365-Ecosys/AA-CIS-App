"use client";
// app/admin/review/SyncLine.tsx — AA-1302 (S315): after tours are approved here, one line says TripPlanner, Booking and
// the agencies are being updated, until the tour sync check (AA-1428, services/tour_sync/) passes after them
// (GET /admin/review-queue/sync, services/quality/review_tabs.sync). "Not in step" when a run after them found a copy
// that differs. Nothing when every approved tour is proved in step.

import { useQuery } from "@tanstack/react-query";
import { Callout, relativeTime, SPACE, useLang, useT } from "../../_kit";
import { syncLine } from "@/lib/reviewTabs";
import { fetchReviewSync } from "./reviewApi";
import { Q } from "./queue.messages";

// technical-constant: how often the open page asks again (a read of two small rows); the check itself runs on its own
// schedule (services/tour_sync/schedule.py)
const REFRESH_MS = 60_000;
const RUN_STATUS = { passed: "runPassed", failed: "runFailed", not_ready: "runNotReady" } as const;

export function SyncLine() {
  const t = useT(Q);
  const lang = useLang();
  const { data, dataUpdatedAt } = useQuery({ queryKey: ["review-queue-sync"], queryFn: fetchReviewSync, refetchInterval: REFRESH_MS });
  const line = syncLine(data);   // "how long ago" is counted from the answer's time (dataUpdatedAt): render stays pure
  if (!line || !data) return null;
  const run = data.run;
  const status = run ? RUN_STATUS[run.status as keyof typeof RUN_STATUS] : undefined;
  return (
    <Callout tone={line === "updating" ? "info" : "warning"} role="status" testId="review-sync-line"
      title={line === "updating" ? t("syncUpdating", data.published) : t("syncNotInStep", data.published)}
      style={{ marginBottom: SPACE.md }}>
      {line === "updating" ? t("syncUpdatingBody") : t("syncNotInStepBody")}{" "}
      {run && status ? t("syncLastRun", relativeTime(run.started_at, dataUpdatedAt, lang), t(status)) : t("syncNeverRun")}
    </Callout>
  );
}
