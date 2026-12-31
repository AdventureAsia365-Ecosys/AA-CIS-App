// app/admin/upload/importJob.ts — AA-1488: a preview or a save runs as a job of the worker. This file starts one and asks
// for its state until it ends; its answer is the one the page always had. Every failure is an Error with a sentence for
// the person. Tested by lib/aa1488ImportJob.test.mjs.

import type { MatchPair } from "./reviewRows";

export type JobPhase = "reading" | "checking" | "comparing" | "saving";
/** Where a running import is; `phase` null: it waits for the worker. */
export interface JobProgress { phase: JobPhase | null; done: number; total: number }

/** GET /admin/tour-imports/{job_id}. */
export interface JobState<T> extends JobProgress {
  status: "queued" | "running" | "succeeded" | "failed";
  result: T | null;
  expired: boolean;        // a preview past the hours it is kept
  error: { code: "refused" | "failed" | "cancelled"; message: string | null } | null;
}

export interface JobWords {
  start: (status: number) => string;
  stopped: (why: string | null) => string;
  cancelled: string;
  expired: string;
  lost: string;
}

export interface JobRequest { s3Key: string; tabs?: string[]; matches?: MatchPair[] }

const URL = "/api/admin/tour-imports";
/** A small file ends within seconds, so the first looks are close together. */
export const LOOK_AFTER_MS = [700, 1000, 1500, 2000];
export const MISSED_LOOKS = 10;

/** The job of this request; the same request again answers the job that already does it. */
export async function startJob(q: JobRequest, dryRun: boolean, words: JobWords): Promise<string> {
  const res = await fetch(URL, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ s3_key: q.s3Key, dry_run: dryRun, tabs: q.tabs, matches: q.matches }) });
  const body = await res.json().catch(() => null);
  if (res.ok && typeof body?.job_id === "string") return body.job_id;
  throw new Error(typeof body?.detail === "string" ? body.detail : words.start(res.status));
}

function whyNot<T>(job: JobState<T>, words: JobWords): string {
  if (job.expired) return words.expired;
  if (job.error?.code === "refused" && job.error.message) return job.error.message;
  return job.error?.code === "cancelled" ? words.cancelled : words.stopped(job.error?.message ?? null);
}

/** One look: the state, or null when the answer did not come (the network, a deploy) and the next look may have it. */
async function look<T>(jobId: string, words: JobWords): Promise<JobState<T> | null> {
  const res = await fetch(`${URL}/${jobId}`).catch(() => null);
  if (res && res.status >= 400 && res.status < 500 && res.status !== 429) throw new Error(words.start(res.status));
  return res?.ok ? ((await res.json().catch(() => null)) as JobState<T> | null) : null;
}

/** The answer of an ended job, undefined while it waits or runs; a job without an answer ends with its reason. */
function answerOf<T>(job: JobState<T>, words: JobWords): T | undefined {
  if (job.status === "queued" || job.status === "running") return undefined;
  if (job.status === "succeeded" && job.result) return job.result;
  throw new Error(whyNot(job, words));
}

const progressOf = <T,>(job: JobState<T>): JobProgress =>
  ({ phase: job.status === "queued" ? null : job.phase, done: job.done, total: job.total });

const wait = (ms: number) => new Promise<void>((done) => { setTimeout(done, ms); });

/** Asks until the job ends. When `signal` stops it (the page is closed) the promise stays open: nobody waits for it. */
export async function followJob<T>(jobId: string, words: JobWords,
  { onProgress = () => {}, signal, delays = LOOK_AFTER_MS }: {
    onProgress?: (p: JobProgress) => void; signal?: AbortSignal; delays?: number[];
  } = {}): Promise<T> {
  let missed = 0;
  for (let i = 0; missed < MISSED_LOOKS; i++) {
    const job = await look<T>(jobId, words);
    if (signal?.aborted) return new Promise<T>(() => {});
    missed = job ? 0 : missed + 1;
    if (job) {
      const answer = answerOf(job, words);
      if (answer !== undefined) return answer;
      onProgress(progressOf(job));
    }
    await wait(delays[Math.min(i, delays.length - 1)]);
  }
  throw new Error(words.lost);
}
