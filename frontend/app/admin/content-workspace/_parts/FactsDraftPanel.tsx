"use client";
// app/admin/content-workspace/_parts/FactsDraftPanel.tsx — AA-1181 d: the facts draft of a published hand-made tour.
//
// A save of a published tour's facts waits as a draft; the served tour keeps its published facts until a person
// publishes it. The panel says so, shows who wrote it and why, the diff against the live facts (served columns, then
// the cover and each day's photos), and Publish (POST /api/admin/tours/{id}/fact-draft/publish: the two-person rule,
// the stale check and the required list are the API's; it carries the draft version shown, so a save since is 409
// fact_draft_changed) and Discard (DELETE). A stale draft cannot be published. AA-1217: Discard asks in the kit
// ConfirmModal (useConfirm), not the browser's confirm(). AA-1407 PR 3: a writer whose Publish goes to an approver
// sends it for approval (HandOver: Send while its checks pass, Withdraw); an approver is warned when it changed since.

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  ApiError, Badge, Button, DataTable, K, Section, apiSend, useAdminIdentity, useCanWrite, useConfirm, useT, useToast,
  type ColumnDef, type Translator, SPACE, TYPE,
} from "../../../_kit";
import { holdsPublishCap, noteRefusal, showPublish } from "@/lib/publishRefusal";
import { ApprovalNote } from "../../_components/ApprovalNote";
import { mayHandOver } from "../../_components/DraftSendControl";
import { HandOver, SentWarning } from "../../_components/HandOver";
import {
  DRAFT_TEXT_FIELDS, draftActions, draftValue, factDraftApi, factDraftPublishUrl, type DraftField, type DraftTextField, type FactsDraft,
} from "@/lib/contentWorkspace";
import { CW } from "../messages";
import { stack } from "./stack";

type T = Translator<typeof CW.en>;
const NOTE: React.CSSProperties = { margin: 0, fontSize: TYPE.small, color: K.ink3 };

/** The label of a diff line in the UI language. */
function fieldLabel(f: DraftField, t: T): string {
  if (f.field === "cover_photo") return t("fd_cover_photo");
  if (f.field === "day_photos") return t("fd_day_photos", f.day ?? 0);
  if ((DRAFT_TEXT_FIELDS as readonly string[]).includes(f.field)) return t(`fd_${f.field as DraftTextField}` as const);
  return f.field;
}

function valueText(v: unknown, t: T): string {
  const shown = draftValue(v);
  return typeof shown === "number" ? t("fdPhotos", shown) : shown;
}

/** The toast of a refused publish: the incomplete required list and a draft saved since in the page's words, else
 *  the API's message. */
function refusal(e: unknown, t: T): string {
  if (e instanceof ApiError && e.code === "required_missing") return t("fdIncomplete");
  if (e instanceof ApiError && e.code === "fact_draft_changed") return t("fdChanged");
  return (e as Error).message;
}

function useDraftAction(tourId: string, version: string | null, t: T) {
  const qc = useQueryClient();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const { confirm, confirmDialog } = useConfirm();
  const run = async (publish: boolean) => {
    if (!publish && !(await confirm({ title: t("fdDiscardConfirm"), consequence: t("fdDiscardConsequence"),
      confirmLabel: t("fdDiscard"), destructive: true }))) return;
    setBusy(true);
    try {
      await apiSend(publish ? factDraftPublishUrl(tourId, version) : factDraftApi(tourId),
        { method: publish ? "POST" : "DELETE" });
      toast.success(publish ? t("fdPublished") : t("fdDiscarded"), 4000);
      void qc.invalidateQueries({ queryKey: ["content-workspace-tour", tourId] });
      void qc.invalidateQueries({ queryKey: ["content-workspace-history", tourId] });
      void qc.invalidateQueries({ queryKey: ["content-workspace-tours"] });
    } catch (e) {
      toast.error(refusal(e, t), 6000);
    } finally {
      setBusy(false);
    }
  };
  return { busy, run, confirmDialog };
}

export function FactsDraftPanel({ tourId, draft, twoPerson }: {
  tourId: string; draft: FactsDraft; twoPerson: boolean;
}) {
  const t = useT(CW);
  // AA-1215: the role's capability AND a session that may change data (useCanWrite): a read-only session gets none.
  // AA-1407: a Publish the API would refuse is replaced by who approves (the server's publish_refusal)
  const publish = showPublish(useCanWrite(["content.publish", "review.act"]), draft.publish_refusal);
  const { role } = useAdminIdentity();
  const refusal = noteRefusal(holdsPublishCap(role), draft.publish_refusal);
  const write = useCanWrite("content.write");
  const { busy, run, confirmDialog } = useDraftAction(tourId, draft.version, t);
  const qc = useQueryClient();
  const acts = draftActions(draft, { publish, write });
  const columns: ColumnDef<DraftField, unknown>[] = [
    { id: "field", header: t("fdField"), accessorFn: (f) => fieldLabel(f, t),
      cell: ({ row: { original: f } }) => <Badge tone={f.stale ? "danger" : "warning"}>{fieldLabel(f, t)}</Badge> },
    { id: "live", header: t("fdLive"), accessorFn: (f) => valueText(f.current, t) },
    { id: "draft", header: t("fdDraft"), accessorFn: (f) => valueText(f.after, t) },
  ];
  return (
    <Section title={t("fdTitle")} testId="cw-facts-draft">
      <div style={stack(8)}>
        {confirmDialog}
        <p style={{ ...NOTE, color: K.ink }}>{t("fdIntro", draft.author, draft.reason)}</p>
        <p style={NOTE}>{t("fdLiveStays")}</p>
        {draft.editors.length > 1 && <p style={NOTE}>{t("fdEditors", draft.editors.join(", "))}</p>}
        {acts.blocked && <p role="alert" style={{ ...NOTE, color: K.danger }}>{t("fdStale")}</p>}
        {twoPerson && <p style={NOTE}>{t("fdTwoPerson")}</p>}
        <DataTable<DraftField> tableId="cw-facts-draft-diff" data={draft.fields} columns={columns}
          getRowId={(f) => `${f.field}-${f.day ?? 0}`} searchable={false} paginate={false} compact />
        <SentWarning mark={draft.sent_for_approval} canPublish={acts.publish} testId="cw-facts-sent-warning" />
        <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
          {acts.publish && (
            <Button variant="primary" disabled={busy} onClick={() => void run(true)}>{t("fdPublish")}</Button>
          )}
          {acts.discard && (
            <Button variant="secondary" disabled={busy} onClick={() => void run(false)}>{t("fdDiscard")}</Button>
          )}
        </div>
        <HandOver kind="facts" ids={{ tourId }} mark={draft.sent_for_approval} problem={draft.send_problem}
          canSend={mayHandOver(write, publish, draft.publish_refusal)} dirty={false} idle={!busy}
          onDone={() => void qc.invalidateQueries({ queryKey: ["content-workspace-tour", tourId] })}
          testId="cw-facts-hand-over" />
        {refusal && (
          <ApprovalNote code={refusal} serverMessage={draft.publish_refusal_message} testId="cw-facts-approval-note" />
        )}
      </div>
    </Section>
  );
}
