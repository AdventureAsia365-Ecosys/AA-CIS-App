"use client";
// app/admin/review/AssignModal.tsx — AA-1368. Give Review Queue rows a reviewer and a due date: the selected rows, or
// every unassigned pending row of the page's policy filter. The reviewer list and the default due date come from the
// API (GET /admin/review-queue/reviewers: active staff with the review permission, the default reviewer first; the
// due days are the setting cis.content.review.due_days). The due date is a day in Vietnam time; the deadline is its
// end. Also the Reviewer cell of the queue (name + due chip).

import { useQuery } from "@tanstack/react-query";
import { UserCheck } from "lucide-react";
import { useState } from "react";
import {
  K, Badge, Button, DateField, Field, Modal, Select, useLang, useT, SPACE, TYPE, formatDay, type Lang, type Translator,
} from "../../_kit";
import { A } from "./assign.messages";
import { assignReviews, fetchReviewers, type AssignResult } from "./reviewApi";
import type { Assignment } from "./reviewModel";

/** "YYYY-MM-DD" of an instant, in Vietnam time (UTC+7, no daylight saving). */
export function ictDay(iso: string | Date): string {
  const t = (typeof iso === "string" ? new Date(iso) : iso).getTime() + 7 * 3600 * 1000;
  return new Date(t).toISOString().slice(0, 10);
}

export type AssignTarget = { ids: string[] } | { allUnassigned: true; policy: string };

type Reviewers = Awaited<ReturnType<typeof fetchReviewers>>;

/** The preselected reviewer: the default reviewer, else the first one listed ("" when nobody may review). */
function defaultReviewerId(reviewers: Reviewers["reviewers"]): string {
  return (reviewers.find((r) => r.is_default) ?? reviewers[0])?.id ?? "";
}

/** The request body's scope: the listed rows, or every unassigned row of the page's policy filter. */
function scopeOf(target: AssignTarget) {
  return "ids" in target ? { review_ids: target.ids } : { all_unassigned: true, policy: target.policy };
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
  const dueDay = day ?? (query.data ? ictDay(query.data.default_due_at) : "");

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

  return { query, reviewers, reviewerId, setPicked, dueDay, setDay, busy, error, submit };
}

const NOTE = { fontSize: TYPE.small, color: K.danger } as const;

export function AssignModal({ target, onClose, onDone }: {
  target: AssignTarget;
  onClose: () => void;
  onDone: (result: AssignResult) => void;
}) {
  const t = useT(A);
  const f = useAssignForm(target, onDone, t("assignFailed"));
  const { data, isLoading, isError } = f.query;
  const selected = "ids" in target;
  const nobody = !isLoading && !isError && f.reviewers.length === 0;

  return (
    <Modal
      open
      onClose={() => { if (!f.busy) onClose(); }}
      title={selected ? t("titleSelected", target.ids.length) : t("titleUnassigned")}
      width={520}
      footer={
        <AssignFooter busy={f.busy} ready={!!f.reviewerId && !!f.dueDay} onCancel={onClose} onSubmit={f.submit} />
      }
    >
      <p style={{ fontSize: TYPE.small, color: K.body, lineHeight: 1.6, margin: `0 0 ${SPACE.md}` }}>{t("body")}</p>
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
        <Field label={t("dueDate")} hint={data ? t("dueHint", data.due_days) : undefined}>
          <DateField value={f.dueDay} onChange={f.setDay} min={ictDay(new Date())} disabled={f.busy}
            aria-label={t("dueDate")} />
        </Field>
      </div>
      {f.error && <p style={{ ...NOTE, marginTop: SPACE.md }}>{f.error}</p>}
    </Modal>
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

/** The queue's Reviewer cell: the name and a due chip (Late, Due today, or the day), or "Unassigned". */
export function ReviewerCell({ a }: { a: Assignment | null }) {
  const t = useT(A);
  const lang = useLang();
  if (!a) return <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>{t("unassigned")}</span>;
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
