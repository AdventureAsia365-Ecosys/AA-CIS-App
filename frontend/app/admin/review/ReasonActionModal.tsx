"use client";
// app/admin/review/ReasonActionModal.tsx — AA-916 WM-07. Reject / Dismiss of one review row with the reason chip:
// the chip is preselected from the row's failure codes (lib/writingReasons.ts reviewReason), so the action is one
// click on the confirm button; another chip is one more click. The code goes to the API as `reason_code` (a
// reason-only writing signal, CIS 277). AA-1368: Reject is the reviewer's "fix" decision, with an optional note for
// the writer (kept on the review row).

import { Ban, X } from "lucide-react";
import { useState } from "react";
import { K, Button, Field, Modal, Textarea, useT, useUnsavedClose, SPACE, TYPE } from "../../_kit";
import { M } from "./messages";
import { A } from "./assign.messages";
import { WritingReasonChips } from "../_components/WritingReasonChips";
import { reviewReason, type ReasonCode } from "@/lib/writingReasons";
import type { ReviewItem } from "./reviewModel";

export type ReasonAction = "reject" | "dismiss";

const COPY = {
  reject: { title: "rejectTitle", body: "rejectBody", confirm: "reject" },
  dismiss: { title: "dismissModalTitle", body: "dismissBody", confirm: "dismiss" },
} as const satisfies Record<ReasonAction, { title: keyof typeof M.en; body: keyof typeof M.en; confirm: keyof typeof M.en }>;

export function ReasonActionModal({ action, item, busy, onClose, onConfirm }: {
  action: ReasonAction;
  item: ReviewItem;
  busy: boolean;
  onClose: () => void;
  onConfirm: (reason: ReasonCode, note?: string) => void;
}) {
  const suggested = reviewReason(item.codes);
  const [reason, setReason] = useState<ReasonCode>(suggested);
  const [note, setNote] = useState("");
  const t = useT(M);
  const ta = useT(A);
  const { ifClean, unsavedDialog } = useUnsavedClose(!!note.trim(), { saving: busy });
  const close = () => { if (!busy) ifClean(onClose); };
  const keys = COPY[action];
  const copy = { title: t(keys.title), body: t(keys.body), confirm: t(keys.confirm) };
  return (
    <Modal
      open
      onClose={close}
      title={copy.title}
      width={520}
      footer={
        <>
          <Button variant="ghost" size="sm" onClick={close} disabled={busy}>{t("cancel")}</Button>
          <span data-testid={`review-${action}-confirm`}>
            <Button variant={action === "reject" ? "danger" : "primary"} size="sm" disabled={busy} onClick={() => onConfirm(reason, action === "reject" ? note : undefined)}>
              {action === "reject" ? <X size={12} /> : <Ban size={12} />} {copy.confirm}
            </Button>
          </span>
        </>
      }
    >
      <div style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink, marginBottom: SPACE.xs, overflowWrap: "anywhere" }}>{item.name}</div>
      <p style={{ fontSize: TYPE.small, color: K.body, lineHeight: 1.6, margin: `0 0 ${SPACE.md}` }}>{copy.body}</p>
      <WritingReasonChips value={reason} suggested={suggested} disabled={busy} onChange={setReason} />
      {action === "reject" && (
        <Field label={ta("noteLabel")} style={{ marginTop: SPACE.md }}>
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} rows={3} disabled={busy}
            placeholder={ta("notePlaceholder")} />
        </Field>
      )}
      {unsavedDialog}
    </Modal>
  );
}
