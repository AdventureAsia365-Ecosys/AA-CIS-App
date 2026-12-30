// app/admin/review/reviewApi.ts
// AA-662 PR 2 — review-queue data layer, used with react-query.
// All calls go through the BFF proxy (/api/admin/*) with the reviewer-id header. These are plain
// functions; the page wires them into useQuery/useMutation.

import { adminHeaders, apiGet, apiSend } from "../../_kit";
import type { ReasonCode } from "@/lib/writingReasons";
import type { ReviewWorkspace, SentenceAnswer } from "@/lib/reviewDays";
import { assignQuery } from "@/lib/reviewPolicy";
import { regenerateRefusal } from "@/lib/regenerateRefusal";
import type { CutNote, CutPlace, CutPlan } from "@/lib/sentenceCut";
import type { SyncAnswer, TabCounts } from "@/lib/reviewTabs";

export type ReviewRaw = Record<string, unknown> & {
  id: string | number;
  tour_id: string;
  generated_content_id: string;
};

export type ReviewQueueResponse = {
  data: ReviewRaw[];
  pagination?: { page?: number; page_size?: number; total?: number };
  // AA-739: every country present for this status, independent of the current page/filters.
  // AA-1049: policy_reviews = the elephant-riding policy reviews in this status (any country).
  // AA-1302: tabs = how many rows each tab holds under the other filters
  facets?: { countries?: { country: string; n: number }[]; policy_reviews?: number; would_publish?: number;
    tabs?: TabCounts };
};

export type ReviewQueueQuery = {
  status: string;
  page: number; // 1-based
  pageSize: number;
  country?: string; // "all" = no filter
  score?: string; // all | critical | low | ok
  tourId?: string | null;
  // "all" = no filter; "elephant_riding" = only the elephant-riding policy reviews (AA-1049); "none" = without them
  // (AA-1190)
  policy?: string;
  // AA-1368: the reviewer filter (all | me | none | late | today, lib/reviewPolicy.ts)
  assign?: string;
  // AA-1409: closed automatically (all | auto | yesterday, lib/reviewPolicy.ts CLOSED_FILTERS)
  closed?: string;
  // AA-1410: only the held runs the shadow switch would have published
  wouldPublish?: boolean;
  // AA-1302: fix | ready | policy (lib/reviewTabs.ts); "all" = no tab
  tab?: string;
};

/** Set the filters whose value is not "all" (= no filter) or empty. */
function setFilters(qs: URLSearchParams, filters: Record<string, string | null | undefined>): void {
  for (const [k, v] of Object.entries(filters)) if (v && v !== "all") qs.set(k, v);
}

// AA-739: paging and filters run on the server (the page used to filter a 20-row slice).
export function fetchReviewQueue(q: ReviewQueueQuery): Promise<ReviewQueueResponse> {
  const qs = new URLSearchParams({
    status: q.status,
    page: String(q.page),
    page_size: String(q.pageSize),
  });
  setFilters(qs, { country: q.country, score: q.score, tour_id: q.tourId, policy: q.policy });
  for (const [k, v] of Object.entries(assignQuery(q.assign))) qs.set(k, v);
  setFilters(qs, { closed: q.closed, would_publish: q.wouldPublish ? "1" : null });   // AA-1409, AA-1410
  setFilters(qs, { tab: q.tab });   // AA-1302
  return apiGet<ReviewQueueResponse>(`/api/admin/review-queue?${qs.toString()}`, { admin: true });
}

// AA-1302: the tours approved here that the tour sync check has not proved in step in TripPlanner, Booking and the
// agencies yet (the queue's sync line)
export function fetchReviewSync(): Promise<SyncAnswer> {
  return apiGet<SyncAnswer>("/api/admin/review-queue/sync", { admin: true });
}

// AA-1409: an administrator puts back a row the daily pass closed (an older version of a live tour); 409 when the tour
// is no longer live or a newer version already waits.
export function reopenReview(id: string): Promise<unknown> {
  return apiSend(`/api/admin/review-queue/${id}/reopen`, { method: "POST", admin: true });
}

// AA-1410: approve the ticked rows that would have published, one approve per row (the same checks as Approve)
/** `not_live`: approved rows whose publish to Master failed after the approval was saved (counted in `approved` too). */
export type BatchApproveResult = { approved: number; refused: number; not_live?: number;
  results: { review_id: string; approved: boolean; code: string | null; message: string | null }[] };

export function approveReviewBatch(ids: string[]): Promise<BatchApproveResult> {
  return apiSend<BatchApproveResult>("/api/admin/review-queue/approve-batch",
    { method: "POST", admin: true, body: { review_ids: ids } });
}

/** `exported`: the approved version was published to Master. The API answers 200 with false when the approval was saved
 *  and the publish after it failed. */
export type ApproveResult = { exported?: boolean };

export function approveReview(id: string): Promise<ApproveResult> {
  return apiSend<ApproveResult>(`/api/admin/review-queue/${id}/approve`, { method: "POST", admin: true });
}

// AA-916 WM-07 — Reject / Dismiss carry the reason chip (`reason_code`, a reason-only writing signal). The body is
// optional on the API, so a call without a code keeps the old behaviour.
// AA-1368 — Reject is the reviewer's "fix" decision: `note` tells the writer what to fix (kept on the review row).
export function rejectReview(id: string, reasonCode?: ReasonCode, note?: string): Promise<unknown> {
  const body = { ...(reasonCode ? { reason_code: reasonCode } : {}), ...(note?.trim() ? { note: note.trim() } : {}) };
  return apiSend(`/api/admin/review-queue/${id}/reject`, {
    method: "POST", admin: true, body: Object.keys(body).length ? body : undefined,
  });
}

// ── AA-1368: the reviewer and due date ──
export type Reviewer = { id: string; name: string; role: string; is_business_owner: boolean; is_owner: boolean;
  is_default: boolean };
export type ReviewersResponse = { reviewers: Reviewer[]; due_days: number; default_due_at: string;
  default_choice: string };

export function fetchReviewers(): Promise<ReviewersResponse> {
  return apiGet<ReviewersResponse>("/api/admin/review-queue/reviewers", { admin: true });
}

// all_unassigned: the unassigned pending rows of the page's view (policy, country, score, tour_id: the list's filters)
export type AssignRequest = { review_ids?: string[]; all_unassigned?: boolean; policy?: string; country?: string;
  score?: string; tour_id?: string; assignee_id?: string; due_date?: string };
// remaining: the view's unassigned rows over the API's 500-per-call cap, left for another call
export type AssignResult = { assigned: number; skipped: number; remaining: number; review_ids: string[];
  assignee: { id: string; name: string }; due_at: string };

export function assignReviews(body: AssignRequest): Promise<AssignResult> {
  return apiSend(`/api/admin/review-queue/assign`, { method: "POST", admin: true, body }) as Promise<AssignResult>;
}

// AA-1488: what to check on a pending row; an empty note removes it
export function saveReviewNote(id: string, note: string): Promise<unknown> {
  return apiSend(`/api/admin/review-queue/${id}/note`, { method: "POST", admin: true, body: { note } });
}

export function dismissReview(id: string, reasonCode?: ReasonCode): Promise<unknown> {
  return apiSend(`/api/admin/review-queue/${id}/dismiss`, {
    method: "POST", admin: true, body: reasonCode ? { reason_code: reasonCode } : undefined,
  });
}

/** PATCH edited fields on a generated_content version. */
export function patchGenerated(
  tourId: string,
  generatedContentId: string,
  body: Record<string, unknown>,
): Promise<unknown> {
  return apiSend(`/api/admin/tours/${tourId}/generated/${generatedContentId}`, {
    method: "PATCH",
    body,
    admin: true,
  });
}

export type RevalidateStart = { job_id: string };

/** Start a re-validation job; backend returns 202 + job_id. */
export async function startRevalidate(
  tourId: string,
  generatedContentId: string,
  // AA-994: the caller's UI-language message when the API sends no detail.
  failMessage: (status: number) => string = (s) => `Could not start re-validation (${s})`,
): Promise<RevalidateStart> {
  const res = await fetch(
    `/api/admin/tours/${tourId}/generated/${generatedContentId}/revalidate`,
    { method: "POST", headers: adminHeaders() },
  );
  if (res.status !== 202) {
    const e = await res.json().catch(() => ({}));
    throw new Error(e.detail || failMessage(res.status));
  }
  return res.json();
}

/**
 * Enqueue a full-pipeline regenerate for one tour. Backend returns 202 + job_id immediately
 * (async), so the caller does NOT block on completion (AA-719: non-blocking regenerate).
 */
export async function startRegenerate(args: {
  tourId: string;
  // AA-916 WM-07 — the review row and the chip: the API writes one reason-only signal per job it creates
  // (a dedup double click writes none); neither goes into the job payload.
  reviewId?: string;
  reasonCode?: ReasonCode;
  // AA-994: the caller's UI-language message when the API sends no detail.
  failMessage?: (status: number) => string;
  // AA-1305: the caller's words for a tour another job is rewriting (409 tours_refused, in_progress).
  inProgressMessage?: string;
}): Promise<{ job_id: string }> {
  const res = await fetch(`/api/admin/run-tour-async`, {
    method: "POST",
    headers: adminHeaders(true),
    body: JSON.stringify({
      tour_id: args.tourId,
      batch_id: crypto.randomUUID(),
      tenant_id: "00000000-0000-0000-0000-000000000001",
      // AA-1024 A2: no model_tier: the run uses the s1_generate route (AI providers › Routing); the API refuses one.
      allow_auto_upgrade: false,
      ...(args.reviewId && args.reasonCode ? { review_id: args.reviewId, reason_code: args.reasonCode } : {}),
    }),
  });
  if (res.status !== 202) {
    const e = await res.json().catch(() => ({}));
    throw new Error(regenerateRefusal(e.detail, args.inProgressMessage)
      ?? (args.failMessage ?? ((s) => `Could not start regeneration (${s})`))(res.status));
  }
  return res.json();
}

export type JobOutcome = "succeeded" | "failed" | "interrupted" | "timeout";

/** Poll a job to a terminal state. Used by Re-validate (which must read the row verdict after). */
export async function pollJob(jobId: string, ceilingMs = 120_000): Promise<JobOutcome> {
  const deadline = Date.now() + ceilingMs;
  while (Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 2000));
    try {
      const job = await apiGet<{ status: string }>(`/api/admin/jobs/${jobId}`, { admin: true });
      if (job.status === "succeeded") return "succeeded";
      if (job.status === "failed") return "failed";
      if (job.status === "interrupted") return "interrupted";
    } catch {
      /* transient — keep polling */
    }
  }
  return "timeout";
}

/** Read one row's current revalidate_passed from the queue (verdict lives on the row). */
export async function fetchRevalidateState(reviewId: string): Promise<boolean | null> {
  try {
    const d = await apiGet<ReviewQueueResponse>(`/api/admin/review-queue`, { admin: true });
    const row = (d.data || []).find((r) => String(r.id) === reviewId);
    if (!row) return null;
    return row.revalidate_passed === true ? true : row.revalidate_passed === false ? false : null;
  } catch {
    return null;
  }
}

// AA-845 — per-sentence source check. Each grounded sentence of the row's version, its latest Jev
// a1_claim_supported verdict and the reviewer's label. "Mark unsupported" stamps truth=False on that
// sentence only (a whole-version reject never labels sentences).
export type ClaimVerdict = { zone: string; mode: string; probability: number | null; at: string | null };
export type ClaimLabel = { truth: boolean | null; source: string | null; at: string | null; by: string | null };
export type ReviewClaim = {
  index: number;
  field: string;
  day: number | null;
  sentence: string;
  subject_key: string;
  verdict: ClaimVerdict | null;
  promise_probability: number | null;
  label: ClaimLabel | null;
  marked_unsupported: boolean;
  kept?: boolean;
};
export type ReviewClaimsResponse = {
  review_id: string;
  generated_content_id: string;
  review_status: string;
  human_edited: boolean;
  claims: ReviewClaim[];
  with_verdict: number;
  marked_unsupported: number;
};

export function fetchReviewClaims(reviewId: string): Promise<ReviewClaimsResponse> {
  return apiGet<ReviewClaimsResponse>(`/api/admin/review-queue/${reviewId}/claims`, { admin: true });
}

/** One answer about one sentence (`keys`: every checked piece of it, stored together or not at all): `unsupported` or `kept`, true to set it, false to take it back. `replace`: yes, over
 * another person's answer (without it the API says whose it is: 409 other_answer). */
export type AnswerBody = { unsupported: boolean } | { kept: boolean; basis?: SentenceAnswer["basis"] };

export function labelReviewClaim(reviewId: string, keys: string[], answer: AnswerBody,
  replace = false): Promise<{ rows_updated: number; answer: SentenceAnswer | null }> {
  return apiSend(`/api/admin/review-queue/${reviewId}/claims/label`, {
    method: "POST",
    body: { subject_key: keys[0], ...(keys.length > 1 ? { also: keys.slice(1) } : {}), ...answer, ...(replace ? { replace } : {}) },
    admin: true,
  });
}

// AA-1375 / AA-1376 / AA-1377 — the per-day editor. The findings read is the review's CURRENT text (the edited copy
// when one is saved) cut into days, with every finding's day and span; a save is the draft save of the review's
// version (a new human version, never an overwrite of the AI one); Publish to Master is the human-attest publish.
export function fetchReviewFindings(reviewId: string): Promise<ReviewWorkspace> {
  return apiGet<ReviewWorkspace>(`/api/admin/review-queue/${reviewId}/findings`, { admin: true });
}

export function saveReviewDraft(
  tourId: string,
  baseVersionNum: number,
  fields: Record<string, unknown>,
  reason: string,
  // AA-1428: the hashes of the text the edit was made on; a field someone else changed since is refused (409
  // stale_fields) instead of overwritten
  shas: Record<string, string> = {},
  // AA-1428: the sentences "Remove this sentence" took out; the audit row of the save names them
  cuts: CutNote[] = [],
): Promise<unknown> {
  const expected = Object.fromEntries(Object.keys(fields).filter((f) => shas[f]).map((f) => [f, shas[f]]));
  // audit data never blocks a save: the first 100, each sentence shortened (the API keeps the same bounds)
  cuts = cuts.slice(0, 100).map((c) => ({ ...c, sentence: c.sentence.slice(0, 1000) }));
  return apiSend(`/api/admin/tours/${tourId}/draft`, {
    method: "PUT",
    body: { fields, reason, base_version_num: baseVersionNum, expected, ...(cuts.length ? { cuts } : {}) },
    admin: true,
  });
}

/** AA-1428: what removing a sentence from the text in the editor would do (by code, writes nothing). `take`: the ids
 * ticked; null: the sentence and its plain copies. */
export function planSentenceCut(reviewId: string, place: CutPlace, sentence: string, fields: Record<string, unknown>,
  take: string[] | null): Promise<CutPlan> {
  return apiSend(`/api/admin/review-queue/${reviewId}/sentences/plan`, {
    method: "POST", admin: true,
    body: { place: { field: place.field, day_index: place.day_index, item: place.item }, sentence, fields, take },
  });
}

export function publishReview(reviewId: string, textSha: string, confirm: string[]): Promise<unknown> {
  return apiSend(`/api/admin/review-queue/${reviewId}/publish`, {
    method: "POST",
    body: { text_sha: textSha, confirm },
    admin: true,
  });
}

/** The switch-off path: the edited copy's own publish, which needs its checks to have passed. */
export function publishCheckedDraft(tourId: string): Promise<unknown> {
  return apiSend(`/api/admin/tours/${tourId}/draft/publish`, { method: "POST", admin: true });
}
