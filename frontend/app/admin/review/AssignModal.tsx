"use client";
// app/admin/review/AssignModal.tsx — AA-1368. Give Review Queue rows a reviewer and a due date: the selected rows, or
// every unassigned pending row of the page's policy filter. The reviewer list and the default due date come from the
// API (GET /admin/review-queue/reviewers: active staff with the review permission, the default reviewer first; the
// due days are the setting cis.content.review.due_days). The due date is a day in Vietnam time; the deadline is its
// end. Also the Reviewer cell of the queue (name + due chip).

import { useQuery } from "@tanstack/react-query";
import { UserCheck } from "lucide-react";
import { useState } from "react";
import { K, Badge, Button, DateField, Field, Modal, Select, useLang, useT, SPACE, TYPE, formatDay } from "../../_kit";
import { A } from "./assign.messages";
import { assignReviews, fetchReviewers, type AssignResult } from "./reviewApi";
import type { Assignment } from "./reviewModel";

/** "YYYY-MM-DD" of an instant, in Vietnam time (UTC+7, no daylight saving). */
export function ictDay(iso: string | Date): string {
  const t = (typeof iso === "string" ? new Date(iso) : iso).getTime() + 7 * 3600 * 1000;
  return new Date(t).toISOString().slice(0, 10);
}

export type AssignTarget = { ids: string[] } | { allUnassigned: true; policy: string };

export function AssignModal({ target, onClose, onDone }: {
  target: AssignTarget;
  onClose: () => void;
  onDone: (result: AssignResult) => void;
}) {
  const t = useT(A);
  const { data, isLoading, isError } = useQuery({ queryKey: ["review-reviewers"], queryFn: fetchReviewers });
  const [picked, setPicked] = useState<string | null>(null);
  const [day, setDay] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reviewers = data?.reviewers ?? [];
  const reviewerId = picked ?? reviewers.find((r) => r.is_default)?.id ?? reviewers[0]?.id ?? "";
  const dueDay = day ?? (data ? ictDay(data.default_due_at) : "");
  const today = ictDay(new Date());
  const many = "ids" in target ? target.ids.length : 0;

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      const scope = "ids" in target ? { review_ids: target.ids } : { all_unassigned: true, policy: target.policy };
      onDone(await assignReviews({ ...scope, assignee_id: reviewerId, due_date: dueDay || undefined }));
    } catch (e) {
      setError(e instanceof Error ? e.message : t("assignFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      onClose={() => { if (!busy) onClose(); }}
      title={"ids" in target ? t("titleSelected", many) : t("titleUnassigned")}
      width={520}
      footer={
        <>
          <Button variant="ghost" size="sm" onClick={onClose} disabled={busy}>{t("cancel")}</Button>
          <span data-testid="review-assign-confirm">
            <Button variant="primary" size="sm" disabled={busy || !reviewerId || !dueDay} onClick={submit}>
              <UserCheck size={12} /> {t("assign")}
            </Button>
          </span>
        </>
      }
    >
      <p style={{ fontSize: TYPE.small, color: K.body, lineHeight: 1.6, margin: `0 0 ${SPACE.md}` }}>{t("body")}</p>
      {isError && <p style={{ fontSize: TYPE.small, color: K.danger }}>{t("loadFailed")}</p>}
      {!isLoading && !isError && reviewers.length === 0 && (
        <p style={{ fontSize: TYPE.small, color: K.danger }}>{t("noReviewers")}</p>
      )}
      <div style={{ display: "grid", gap: SPACE.md }}>
        <Field label={t("reviewer")}>
          <Select value={reviewerId} onChange={(e) => setPicked(e.target.value)} disabled={busy || isLoading}>
            {reviewers.map((r) => (
              <option key={r.id} value={r.id}>{r.is_default ? t("reviewerDefault", r.name) : r.name}</option>
            ))}
          </Select>
        </Field>
        <Field label={t("dueDate")} hint={data ? t("dueHint", data.due_days) : undefined}>
          <DateField value={dueDay} onChange={setDay} min={today} disabled={busy} aria-label={t("dueDate")} />
        </Field>
      </div>
      {error && <p style={{ fontSize: TYPE.small, color: K.danger, marginTop: SPACE.md }}>{error}</p>}
    </Modal>
  );
}

const DUE_TONE = { late: "danger", today: "warning", upcoming: "neutral" } as const;

/** The queue's Reviewer cell: the name and a due chip (Late, Due today, or the day), or "Unassigned". */
export function ReviewerCell({ a }: { a: Assignment | null }) {
  const t = useT(A);
  const lang = useLang();
  if (!a) return <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>{t("unassigned")}</span>;
  const label = a.due_state === "late" ? t("late") : a.due_state === "today" ? t("dueToday")
    : a.due_at ? t("due", formatDay(ictDay(a.due_at), lang)) : null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], alignItems: "flex-start", maxWidth: 160 }}>
      <span style={{ fontSize: TYPE.caption, color: K.ink, fontWeight: 600 }}>
        {a.assignee_name}{a.assignee_active ? "" : ` ${t("inactive")}`}
      </span>
      {label && <Badge tone={a.due_state ? DUE_TONE[a.due_state] : "neutral"}>{label}</Badge>}
    </div>
  );
}
