// lib/jobDiagnosis.ts — AA-1311: why a job of Platform › Jobs did not simply succeed, and the one thing to do next. Pure,
// so the node tests import it; the words are in app/admin/jobs/messages.ts (why_<cause>, next_<step>).
//
// It reads only what the job read returns. The error text is written by shared/jobs/worker.py failure_outcome
// ("<exception class>: <message>", or "<typed code>: <detail>") and by shared/jobs/queue.py (lease, release, reschedule:
// plain words). A cause is named only when the class, the code or the runner's own words say it; any other error is
// "unknown" and the drawer says so.

export interface DiagnosedJob {
  kind: string;
  status: string;
  error: string | null;
  progress: Record<string, unknown> | null;
  payload?: Record<string, unknown> | null;
  cancel_requested?: boolean;
  /** GET /admin/job-runner/jobs[/{id}]: failed on an error the runner never repeats (shared/jobs/registry.py). */
  non_retryable?: boolean;
  locked_until?: string | null;
  started_at?: string | null;
}

export type JobState = "failed" | "retrying" | "held" | "stuck";
export type JobCause =
  | "refused" | "pieceFailed" | "stageOff" | "llmRefused" | "workerLost" | "restarts" | "waitedOut" | "timeout"
  | "connection" | "busy" | "unknown" | "noError" | "jevCap" | "tenantBudget" | "budget" | "noWorker" | "leaseOver" | "slow" | "waveHold";
export type JobStep =
  | "newRun" | "rewritePiece" | "stageOn" | "llmAccounts" | "checkWorkers" | "checkService" | "retryOnce" | "readError"
  | "waitQueued" | "waitRunning" | "release" | "approveTenant" | "raiseBudget" | "startWorker" | "waitReaper" | "watch" | "waitHold";
export interface Diagnosis { state: JobState; cause: JobCause; next: JobStep }

/** What the page knows beside the job: the clock of the read, the kind's expected time, a live worker (null = unknown). */
export interface DiagnosisContext { now: number; expectedSeconds?: number; workerAlive?: boolean | null }

/** A recompute held above its Jev spend cap (services/recompute/errors.JEV_CAP_HELD). */
export const JEV_CAP_HELD = "recompute_jev_cap";

/** May the pages offer Retry? A finished job that did not succeed, unless its error is one the runner never repeats. */
export function canRetry(job: Pick<DiagnosedJob, "status" | "non_retryable">): boolean {
  return ["failed", "stopped_budget", "cancelled"].includes(job.status) && !retryBlocked(job);
}

export function retryBlocked(job: Pick<DiagnosedJob, "status" | "non_retryable">): boolean {
  return job.status === "failed" && job.non_retryable === true;
}

/** The class of the error: its Python class, or the AWS error code botocore names in a ClientError. */
function errorClass(error: string): string {
  const cls = /^([A-Za-z_]\w*):/.exec(error)?.[1] ?? "";
  if (cls !== "ClientError") return cls;
  return /^ClientError: An error occurred \((\w+)\)/.exec(error)?.[1] ?? cls;
}

// What the runner or a typed code wrote at the start of the text, first match wins.
const BY_TEXT: [RegExp, JobCause][] = [
  [/^llm_access_denied\b[\s\S]*stage '[^']+' is switched off/, "stageOff"],
  [/^llm_access_denied\b/, "llmRefused"],
  [/^t9_piece_failed\b/, "pieceFailed"],
  [/^lease expired/, "workerLost"],
  [/^stopped mid-run \d+ times/, "restarts"],
  [/^rescheduled \d+ times without finishing/, "waitedOut"],
];
const BY_CLASS: [RegExp, JobCause][] = [
  [/Timeout|TimedOut/, "timeout"],
  [/RateLimit|Throttl|TooManyRequests|Overloaded|ServiceUnavailable/, "busy"],
  [/Connection|ConnectError|Disconnected/, "connection"],
];

/** The cause an attempt's error text names. */
export function errorCause(error: string | null | undefined): JobCause {
  const text = (error ?? "").trim();
  if (!text) return "noError";
  const cls = errorClass(text);
  const hit = BY_TEXT.find(([rule]) => rule.test(text)) ?? BY_CLASS.find(([rule]) => rule.test(cls));
  return hit?.[1] ?? "unknown";
}

const FAILED_STEP: Partial<Record<JobCause, JobStep>> = {
  stageOff: "stageOn", llmRefused: "llmAccounts", pieceFailed: "rewritePiece", workerLost: "checkWorkers",
  restarts: "checkWorkers", waitedOut: "checkService", timeout: "retryOnce", connection: "retryOnce", busy: "retryOnce",
};

function failed(job: DiagnosedJob): Diagnosis {
  const named = errorCause(job.error);
  const cause = job.non_retryable && named === "unknown" ? "refused" : named;
  const next = FAILED_STEP[cause] ?? (job.non_retryable ? "newRun" : "readError");
  return { state: "failed", cause, next };
}

function held(job: DiagnosedJob): Diagnosis {
  const error = job.error ?? "";
  if (job.kind === "recompute" && error.startsWith(JEV_CAP_HELD)) return { state: "held", cause: "jevCap", next: "release" };
  if (error.startsWith("tenant_ai_budget_approval")) return { state: "held", cause: "tenantBudget", next: "approveTenant" };
  return { state: "held", cause: "budget", next: "raiseBudget" };
}

const time = (v: unknown) => (typeof v === "string" ? new Date(v).getTime() : NaN);

/** Handed back to the queue by a stopping worker, and not picked up and put back for another reason since. */
function handedBack(p: Record<string, unknown>): boolean {
  const at = time(p.last_released_at);
  return at > 0 && !(time(p.attempt_started_at) > at);
}

/** Why the runner keeps a queued tour of a wave waiting (shared/jobs/wave_items.WAITING_KEY), in its own words. */
export function runnerHold(job: Pick<DiagnosedJob, "status" | "progress">): string | null {
  const why = job.progress?.wave_db_hold;
  return job.status === "queued" && typeof why === "string" && why ? why : null;
}

function queued(job: DiagnosedJob, ctx: DiagnosisContext): Diagnosis | null {
  if (ctx.workerAlive === false) return { state: "stuck", cause: "noWorker", next: "startWorker" };
  if (runnerHold(job)) return { state: "held", cause: "waveHold", next: "waitHold" };
  if (handedBack(job.progress ?? {})) return { state: "retrying", cause: "restarts", next: "waitQueued" };
  return job.error ? { state: "retrying", cause: errorCause(job.error), next: "waitQueued" } : null;
}

function running(job: DiagnosedJob, ctx: DiagnosisContext): Diagnosis | null {
  if (time(job.locked_until) < ctx.now) return { state: "stuck", cause: "leaseOver", next: "waitReaper" };
  // the current attempt's start (started_at keeps the first attempt's)
  const start = time(job.progress?.attempt_started_at ?? job.started_at);
  if (!job.cancel_requested && ctx.expectedSeconds && ctx.now - start > ctx.expectedSeconds * 1000)
    return { state: "stuck", cause: "slow", next: "watch" };
  return job.error ? { state: "retrying", cause: errorCause(job.error), next: "waitRunning" } : null;
}

/** Null = nothing to explain: the job waits its turn, runs normally, succeeded or was cancelled. */
export function diagnoseJob(job: DiagnosedJob, ctx: DiagnosisContext): Diagnosis | null {
  if (job.status === "failed") return failed(job);
  if (job.status === "stopped_budget") return held(job);
  if (job.status === "queued") return queued(job, ctx);
  if (job.status === "running") return running(job, ctx);
  return null;
}

/** The page where the next step is done (null = here, or outside the admin). */
export function stepHref(next: JobStep, tenantHref: string | null): string | null {
  if (next === "stageOn") return "/admin/ai-gateway?tab=controls";
  if (next === "llmAccounts") return "/admin/ai-gateway?tab=providers";
  if (next === "raiseBudget") return "/admin/ai-gateway?tab=budgets";
  if (next === "checkWorkers" || next === "startWorker") return "/admin/jobs?tab=queue";
  return next === "approveTenant" ? tenantHref : null;
}
