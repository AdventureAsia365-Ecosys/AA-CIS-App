"use client";
// app/admin/jobs/useJobsUrl.ts — AA-1293: links that arrive while the Jobs page is open (the command palette, Back), and
// the "retry" link. The page writes its view to the address with history.replaceState and read it once when it opened, so a
// link to /admin/jobs?... from the page itself changed nothing.
//
// The retry link (/admin/jobs?job=<id>&act=retry, lib/adminSearch.ts) only asks: `act` is read once and taken off the
// address, so a reload asks nothing; then the job is read, and the page's own confirm runs before anything is sent.

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useCanWrite, useT, useToast } from "../../_kit";
import { canRetry } from "@/lib/jobDiagnosis";
import { jobQuery, type Job } from "./jobsShared";
import { JOBS } from "./messages";

/** The job a retry link names, taken off the address; null without one. */
function takeRetry(): string | null {
  const p = new URLSearchParams(window.location.search);
  if (p.get("act") !== "retry") return null;
  p.delete("act");
  const qs = p.toString();
  window.history.replaceState(null, "", qs ? `?${qs}` : window.location.pathname);
  return p.get("job");
}

/** `search`: the address's query (useSearchParams). `onUrl` runs when it changed; `retry` is the page's Retry, which asks
 *  first. */
export function useJobsUrl({ search, onUrl, retry }: { search: string; onUrl: () => void; retry: (job: Job) => void }) {
  const t = useT(JOBS);
  const toast = useToast();
  const qc = useQueryClient();
  const mayRetry = useCanWrite("ops.write");

  async function retryFromLink(id: string) {
    try {
      const job = await qc.fetchQuery({ ...jobQuery(id), staleTime: 0 });
      if (latest.current.mayRetry && canRetry(job)) latest.current.retry(job);
      else toast.error(t("retryNotOffered"));
    } catch (e) {
      toast.error(t("retryNotRead", e instanceof Error ? e.message : String(e)));
    }
  }

  const latest = useRef({ onUrl, retry, mayRetry, retryFromLink });
  useEffect(() => {
    latest.current = { onUrl, retry, mayRetry, retryFromLink };
  });
  useEffect(() => {
    latest.current.onUrl();
    // After this commit: on the first load Next takes over history.replaceState only once the page has mounted.
    const timer = setTimeout(() => {
      const id = takeRetry();
      if (id) void latest.current.retryFromLink(id);
    }, 0);
    return () => clearTimeout(timer);
  }, [search]);
}
