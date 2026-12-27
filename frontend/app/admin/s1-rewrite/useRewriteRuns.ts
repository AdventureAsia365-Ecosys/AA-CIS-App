"use client";
// app/admin/s1-rewrite/useRewriteRuns.ts — AA-1305: reads the rewrite runs from the server while the page is open (every
// 5 seconds while one is going), on open and on reload alike, and tells the page when a tour or a whole run ended.

import { useEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "../../_kit";
import { endedCount, justEnded, pollEvery, type RewriteRun, type RunsAnswer } from "./rewriteRun";

export function useRewriteRuns(on: { tourEnded: () => void; runEnded: (run: RewriteRun) => void }) {
  const q = useQuery({
    queryKey: ["s1-rewrite-runs"],
    queryFn: () => apiGet<RunsAnswer>("/api/admin/s1/runs", { admin: true }),
    refetchInterval: (query) => pollEvery(query.state.data?.runs),
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    retry: false,
  });
  const before = useRef<RewriteRun[] | undefined>(undefined);
  const tell = useRef(on);
  useEffect(() => { tell.current = on; });
  const runs = q.data?.runs;
  useEffect(() => {
    if (!runs) return;
    const was = new Map((before.current ?? []).map((r) => [r.run_id, endedCount(r)]));
    if (runs.some((r) => was.has(r.run_id) && endedCount(r) > (was.get(r.run_id) ?? 0))) tell.current.tourEnded();
    justEnded(before.current, runs).forEach((r) => tell.current.runEnded(r));
    before.current = runs;
  }, [runs]);
  return { runs: runs ?? [], limits: q.data?.limits, failed: q.isError && !q.data, retrying: q.isFetching, reload: q.refetch };
}
