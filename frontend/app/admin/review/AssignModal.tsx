"use client";
// app/admin/review/AssignModal.tsx — AA-1368. Give Review Queue rows a reviewer and a due date: the selected rows, or
// the unassigned pending rows of the page's view (its policy, country, score and tour filters; the dialog shows how
// many before the write, and the API takes the oldest 500 per call). The reviewer list and the default due date come
// from the API (GET /admin/review-queue/reviewers: active staff with the review permission, the default reviewer
// first; the due days are the setting cis.content.review.due_days). The due date is a day in Vietnam time; the
// deadline is its end. Also the Reviewer cell of the queue (name + due chip). AA-1404: "Assign unassigned" leaves the
// elephant-riding policy reviews out unless the view is the policy view (S311 scope change: the daily pass gives them
// to the content writer to reword); the dialog counts and says so, and an unassigned policy row says it waits for a
// writer instead of "Unassigned".

import { useQuery } from "@tanstack/react-query";
import { UserCheck } from "lucide-react";
import { useState } from "react";
import {
  K, Badge, Button, DateField, Field, Modal, Select, useLang, useT, useUnsavedClose, SPACE, TYPE, formatDay, type Lang, type Translator,
} from "../../_kit";
import { assignCountPolicy, assignSkipsPolicyReviews, dueDayProblem } from "@/lib/reviewPolicy";
import { A } from "./assign.messages";
import { AN } from "../_components/ApprovalNote.messages";
import { assignReviews, fetchReviewers, fetchReviewQueue, type AssignResult } from "./reviewApi";
import type { Assignment } from "./reviewModel";
import { usePageLimits } from "../_components/usePageLimits";

/** "YYYY-MM-DD" of an instant, in Vietnam time (UTC+7, no daylight saving). */
export function ictDay(iso: string | Date): string {
  const t = (typeof iso === "string" ? new Date(iso) : iso).getTime() + 7 * 3600 * 1000;
  return new Date(t).toISOString().slice(0, 10);
}

/** The page's view that "Assign unassigned" covers: the same filters as the list ("all" = no filter). */
export type AssignView = { policy: string; country: string; score: string; tourId: string | null };

export type AssignTarget = { ids: string[] } | { allUnassigned: true; view: AssignView };

/** The latest due day a person may pick: a year after today (the API refuses later days). */
function latestDueDay(): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + 365);
  return ictDay(d);
}

type Reviewers = Awaited<ReturnType<typeof fetchReviewers>>;

/** The preselected reviewer: the default reviewer, else the first one listed ("" when nobody may review). */
function defaultReviewerId(reviewers: Reviewers["reviewers"]): string {
  return (reviewers.find((r) => r.is_default) ?? reviewers[0])?.id ?? "";
}

/** The request body's scope: the listed rows, or the unassigned rows of the page's view. */
function scopeOf(target: AssignTarget) {
  if ("ids" in target) return { review_ids: target.ids };
  const v = target.view;
  return {
    all_unassigned: true, policy: v.policy, score: v.score,
    ...(v.country !== "all" ? { country: v.country } : {}), ...(v.tourId ? { tour_id: v.tourId } : {}),
  };
}

/** How many unassigned pending rows the view holds (the list's total with the "unassigned" filter; AA-1404: the "all"
 *  view without the policy reviews, as the API assigns it); null for a selection or while loading. */
function useUnassignedCount(target: AssignTarget): number | null {
  const view = "view" in target ? target.view : null;
  const query = useQuery({
    queryKey: ["review-unassigned-count", view],
    enabled: view !== null,
    queryFn: () => fetchReviewQueue({
      status: "pending", page: 1, pageSize: 1, country: view?.country, score: view?.score, tourId: view?.tourId,
      policy: view ? assignCountPolicy(view.policy) : undefined, assign: "none",
    }),
  });
  return view && query.data ? query.data.pagination?.total ?? query.data.data.length : null;
}

/** The dialog's state: the reviewer and the due day (preselected from the API until the person picks), and submit. */
function useAssignForm(target: AssignTarget, onDone: (result: AssignResult) => void, failed: string) {
  const query = useQuery({ queryKey: ["review-reviewers"], queryFn: fetchReviewers });
  const [picked, setPicked] = useState<string | null>(null);
  const [day, setDay] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reviewers = query.data?.reviewers ?? [];
  const reviewerId = picked ?? defaultReviewerId(reviewers);
  const usualDay = query.data ? ictDay(query.data.default_due_at) : "";
  const dueDay = day ?? usualDay;
  const changed = reviewerId !== defaultReviewerId(reviewers) || dueDay !== usualDay;

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      onDone(await assignReviews({ ...scopeOf(target), assignee_id: reviewerId, due_date: dueDay || undefined }));
    } catch (e) {
      setError(e instanceof Error ? e.message : failed);
    } finally {
      setBusy(false);
    }
  }

  return { query, reviewers, reviewerId, setPicked, dueDay, setDay, changed, busy, error, submit };
}

const NOTE = { fontSize: TYPE.small, color: K.danger } as const;

type AssignForm = ReturnType<typeof useAssignForm>;

/** S309 UAT F7: the problem with the picked due day (before today, after a year ahead), null when it fits. */
function dueProblem(f: Pick<AssignForm, "dueDay">) {
  return dueDayProblem(f.dueDay, ictDay(new Date()), latestDueDay());
}

/** A reviewer and a day in range are picked, and there is something to assign: the selection, or a view whose
 *  unassigned count has loaded and is above zero. */
function canSubmit(f: AssignForm, selected: boolean, count: number | null): boolean {
  return !!f.reviewerId && !!f.dueDay && !dueProblem(f) && (selected || !!count);
}

export function AssignModal({ target, onClose, onDone }: {
  target: AssignTarget;
  onClose: () => void;
  onDone: (result: AssignResult) => void;
}) {
  const t = useT(A);
  const f = useAssignForm(target, onDone, t("assignFailed"));
  const selected = "ids" in target;
  const count = useUnassignedCount(target);
  const { ifClean, unsavedDialog } = useUnsavedClose(f.changed, { saving: f.busy });
  const close = () => { if (!f.busy) ifClean(onClose); };

  return (
    <Modal
      open
      onClose={close}
      title={selected ? t("titleSelected", target.ids.length) : t("titleUnassigned")}
      width={520}
      footer={
        <AssignFooter busy={f.busy} ready={canSubmit(f, selected, count)} onCancel={close} onSubmit={f.submit} />
      }
    >
      <p style={{ fontSize: TYPE.small, color: K.body, lineHeight: 1.6, margin: `0 0 ${SPACE.md}` }}>{t("body")}</p>
      {count !== null && <ViewCount count={count} />}
      {"view" in target && assignSkipsPolicyReviews(target.view.policy) && (
        <p data-testid="review-assign-policy-note" style={{ fontSize: TYPE.small, color: K.body,
          margin: `0 0 ${SPACE.md}` }}>{t("policyExcluded")}</p>
      )}
      <AssignFields f={f} />
      {f.error && <p style={{ ...NOTE, marginTop: SPACE.md }}>{f.error}</p>}
      {unsavedDialog}
    </Modal>
  );
}

/** The dialog's reviewer picker and due day (with the load / nobody-may-review notes above them). */
function AssignFields({ f }: { f: AssignForm }) {
  const t = useT(A);
  const lang = useLang();
  const { data, isLoading, isError } = f.query;
  const nobody = !isLoading && !isError && f.reviewers.length === 0;
  // S309 UAT F7: an out-of-range day says why Assign is off, next to the field
  const problem = dueProblem(f);
  const dueError = problem === "before" ? t("dueTooEarly", formatDay(ictDay(new Date()), lang))
    : problem === "after" ? t("dueTooLate", formatDay(latestDueDay(), lang)) : undefined;
  return (
    <>
      {isError && <p style={NOTE}>{t("loadFailed")}</p>}
      {nobody && <p style={NOTE}>{t("noReviewers")}</p>}
      <div style={{ display: "grid", gap: SPACE.md }}>
        <Field label={t("reviewer")}>
          <Select value={f.reviewerId} onChange={(e) => f.setPicked(e.target.value)} disabled={f.busy || isLoading}>
            {f.reviewers.map((r) => (
              <option key={r.id} value={r.id}>{r.is_default ? t("reviewerDefault", r.name) : r.name}</option>
            ))}
          </Select>
        </Field>
        <Field label={t("dueDate")} hint={data ? t("dueHint", data.due_days) : undefined} error={dueError}>
          <DateField value={f.dueDay} onChange={f.setDay} min={ictDay(new Date())} max={latestDueDay()}
            disabled={f.busy} aria-label={t("dueDate")} />
        </Field>
      </div>
    </>
  );
}

/** The page's toast after an assign: how many went to whom (or nothing to assign), and what the API's cap left over. */
export function toastAssigned(toast: { success: (m: string) => void; info: (m: string) => void },
  t: Translator<(typeof A)["en"]>, r: AssignResult) {
  if (r.assigned > 0) toast.success(t("assigned", r.assigned, r.assignee.name));
  else toast.info(t("nothingAssigned"));
  if (r.remaining > 0) toast.info(t("remaining", r.remaining));
}

/** "N unassigned tours in this view go to the reviewer" (and the API's cap on one call when the view holds more). */
function ViewCount({ count }: { count: number }) {
  const t = useT(A);
  const cap = usePageLimits()?.review.assign_max;
  return (
    <p data-testid="review-assign-count" style={{ fontSize: TYPE.small, color: K.ink, fontWeight: 600,
      margin: `0 0 ${SPACE.md}` }}>
      {count === 0 ? t("viewNone") : t("viewCount", count)}
      {cap !== undefined && count > cap
        && <span style={{ fontWeight: 400, color: K.body }}> {t("viewCap", cap)}</span>}
    </p>
  );
}

function AssignFooter({ busy, ready, onCancel, onSubmit }: {
  busy: boolean;
  ready: boolean;
  onCancel: () => void;
  onSubmit: () => void;
}) {
  const t = useT(A);
  return (
    <>
      <Button variant="ghost" size="sm" onClick={onCancel} disabled={busy}>{t("cancel")}</Button>
      <span data-testid="review-assign-confirm">
        <Button variant="primary" size="sm" disabled={busy || !ready} onClick={onSubmit}>
          <UserCheck size={12} /> {t("assign")}
        </Button>
      </span>
    </>
  );
}

/** The due chip's label: Late, Due today, or the due day; null when the row has no due date. */
function dueLabel(a: Assignment, t: Translator<(typeof A)["en"]>, lang: Lang) {
  if (a.due_state === "late") return t("late");
  if (a.due_state === "today") return t("dueToday");
  return a.due_at ? t("due", formatDay(ictDay(a.due_at), lang)) : null;
}

const DUE_TONE = { late: "danger", today: "warning", upcoming: "neutral" } as const;

/** The queue's Reviewer cell: the name and a due chip (Late, Due today, or the day), or "Unassigned". AA-1404: an
 *  unassigned pending policy review (`policy`) says it waits for a writer to reword it. */
export function ReviewerCell({ a, policy = false }: { a: Assignment | null; policy?: boolean }) {
  const t = useT(A);
  const lang = useLang();
  if (!a) {
    return (
      <span data-testid={policy ? "review-policy-decider" : undefined}
        style={{ fontSize: TYPE.caption, color: K.muted2, maxWidth: 160, display: "inline-block" }}>
        {t(policy ? "policyDecider" : "unassigned")}
      </span>
    );
  }
  const label = dueLabel(a, t, lang);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], alignItems: "flex-start", maxWidth: 160 }}>
      <span style={{ fontSize: TYPE.caption, color: K.ink, fontWeight: 600 }}>
        {a.assignee_name}{a.assignee_active ? "" : ` ${t("inactive")}`}
      </span>
      {label && <Badge tone={a.due_state ? DUE_TONE[a.due_state] : "neutral"}>{label}</Badge>}
    </div>
  );
}

// S312: the note wraps inside the Actions column (its own line under Dismiss / Reject), never past the table edge.
const WAIT_MAX_WIDTH = 180;   // technical-constant: layout width

/** AA-1407: in place of Approve for a role whose approval goes to someone else (the session's content_publish mode):
 *  who the row waits for and when. The viewer's own row (AA-1404: reworded by the writer herself) and an unassigned
 *  row say it waits for an approver. The test id sits on the span (never on a kit component). */
export function ApproverWait({ a, viewerName }: { a: Assignment | null; viewerName: string }) {
  const t = useT(AN);
  const lang = useLang();
  const mine = !!a && !!viewerName && a.assignee_name === viewerName;
  const text = a && !mine
    ? t("waitingFor", a.assignee_name, a.due_at ? formatDay(ictDay(a.due_at), lang) : "")
    : t("waitingForApprover");
  return (
    <span data-testid="review-approver-wait" role="note"
      style={{ display: "block", maxWidth: WAIT_MAX_WIDTH, whiteSpace: "normal", overflowWrap: "anywhere",
        fontSize: TYPE.caption, color: K.muted }}>
      {text}
    </span>
  );
}
