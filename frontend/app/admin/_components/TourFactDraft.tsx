"use client";

// app/admin/_components/TourFactDraft.tsx — AA-1146 T1: the sheet draft of a tour (an Excel re-import merged field by
// field becomes a draft of the tour's facts, never a direct write). Shown on the Original tab of the tour drawer when
// one is waiting: per field the value on the tour now and the draft's value, the stale fields (the tour changed since
// the merge), Publish (POST /api/admin/tours/{id}/fact-draft/publish: the two-person rule, the price rule) and Discard.
// Nothing renders when the tour has no sheet draft or the API is not ready (503 before the database update).
// AA-1181: a sheet never changes a tour made by hand in the content workspace (``hand_made``): the note says so and
// Publish is off (the API refuses it too, 409 fact_draft_hand_made); Discard stays. AA-1181 d: the facts draft of a
// published hand-made tour (``kind`` workspace, saved in the content workspace) is shown and published here too.
// AA-1217: Discard asks in the kit ConfirmModal, not the browser's confirm().
// AA-1407 PR 3: a writer whose Publish goes to an approver sends the draft for approval (HandOver: Send while its checks
// pass, Withdraw); an approver is warned when the draft changed since it was sent.

import { useCallback, useEffect, useState } from "react";
import {
  K, Badge, Button, DataTable, useAdminIdentity, useCanWrite, useConfirm, useT, useToast, type ColumnDef, type Translator,
  SPACE, TYPE,
} from "../../_kit";
import { FACT_DRAFT_HAND_MADE, refusalText } from "@/lib/factDraftErrors";
import { factDraftApi, factDraftPublishUrl } from "@/lib/contentWorkspace";
import { holdsPublishCap, noteRefusal, showPublish } from "@/lib/publishRefusal";
import { can } from "@/lib/rbac";
import type { SendProblem, SentMark } from "@/lib/handOver";
import { ApprovalNote } from "./ApprovalNote";
import { mayHandOver } from "./DraftSendControl";
import { HandOver, SentWarning } from "./HandOver";
import { D } from "./tourDraft.messages";

interface FactField { field: string; before: unknown; after: unknown; current: unknown; stale: boolean }
interface FactDraft {
  id: number; author: string; reason: string; stale: string[]; fields: FactField[]; kind?: "sheet" | "workspace";
  version?: string | null;   // a content workspace draft: the version a publish carries (AA-1181 d)
  sent_for_approval?: SentMark | null;   // AA-1407 PR 3
  send_problem?: SendProblem | null;
}
interface FactState {
  draft: FactDraft | null; two_person_publish: boolean; price_editable: boolean; hand_made?: boolean;
  // AA-1407: the publish gate's answer for this caller on the open draft (null: Publish passes the gate)
  publish_refusal?: string | null; publish_refusal_message?: string | null;
}

function show(v: unknown): string {
  if (v == null || v === "") return "—";
  const s = Array.isArray(v) ? v.join(" · ") : typeof v === "object" ? JSON.stringify(v) : String(v);
  return s.length > 240 ? s.slice(0, 240) + "…" : s;
}

const NOTE = { fontSize: TYPE.caption, color: K.muted, margin: `0 0 ${SPACE.sm}` } as const;

function FactNotes({ state, draft, t }: { state: FactState; draft: FactDraft; t: Translator<typeof D.en> }) {
  const changesPrice = draft.fields.some(f => f.field === "price_raw");
  const workspace = draft.kind === "workspace";
  return (
    <>
      <p style={NOTE}>{t(workspace ? "factWorkspaceIntro" : "factIntro", draft.author, draft.reason)}</p>
      {state.hand_made && !workspace && <p style={{ ...NOTE, color: K.danger }}>{t("factHandMade")}</p>}
      {draft.stale.length > 0 && <p style={{ ...NOTE, color: K.danger }}>{t("factStale")}</p>}
      {state.two_person_publish && <p style={NOTE}>{t("twoPerson")}</p>}
      {changesPrice && !state.price_editable && <p style={NOTE}>{t("factPriceNeedsRole")}</p>}
    </>
  );
}

function useFactDraft(tourId: string) {
  const [state, setState] = useState<FactState | null>(null);
  const [round, setRound] = useState(0);
  const reload = useCallback(() => setRound(n => n + 1), []);
  useEffect(() => {
    let alive = true;
    fetch(`/api/admin/tours/${tourId}/fact-draft`)
      .then(async r => { if (alive) setState(r.ok ? await r.json() : null); })
      .catch(() => { if (alive) setState(null); });
    return () => { alive = false; };
  }, [tourId, round]);
  return { state, reload };
}

export default function TourFactDraft({ tourId }: { tourId: string }) {
  const t = useT(D);
  const toast = useToast();
  const { role } = useAdminIdentity();
  const { state, reload } = useFactDraft(tourId);
  const [busy, setBusy] = useState(false);
  const { confirm, confirmDialog } = useConfirm();
  const canEdit = useCanWrite("content.write");
  const draft = state?.draft;
  if (!state || !draft) return null;

  async function act(method: "POST" | "DELETE", ok: string) {
    setBusy(true);
    try {
      const url = method === "POST" ? factDraftPublishUrl(tourId, draft?.version) : factDraftApi(tourId);
      const r = await fetch(url, { method });
      const body = await r.json().catch(() => ({}));
      if (r.ok) { toast.success(ok, 5000); reload(); }
      else toast.error(refusalText(body, t("failed"), { [FACT_DRAFT_HAND_MADE]: t("factHandMade") }), 6000);
    } finally { setBusy(false); }
  }

  const columns: ColumnDef<FactField, unknown>[] = [
    { id: "field", header: t("factField"), accessorFn: f => f.field,
      cell: ({ row: { original: f } }) => <Badge tone={f.stale ? "danger" : "warning"}>{f.field}</Badge> },
    { id: "current", header: t("factNow"), accessorFn: f => show(f.current) },
    { id: "after", header: t("factNew"), accessorFn: f => show(f.after) },
  ];
  const discard = async () => {
    const ok = await confirm({ title: t("factDiscardConfirm"), consequence: t("discardConsequence"),
      confirmLabel: t("factDiscard"), destructive: true });
    if (ok) act("DELETE", t("factDiscarded"));
  };
  const publishOff = busy || draft.stale.length > 0 || (state.hand_made === true && draft.kind !== "workspace");
  // AA-1407: a Publish the API would refuse is replaced by who approves (the server's publish_refusal)
  const holdsPublish = holdsPublishCap(role);
  const refusal = noteRefusal(holdsPublish, state.publish_refusal);
  const canPublish = showPublish(holdsPublish, state.publish_refusal);
  return (
    <div style={{ border: `1px solid ${K.line}`, borderRadius: 8, padding: `${SPACE.md} ${SPACE.lg}`, marginBottom: SPACE.lg }}>
      {confirmDialog}
      <div style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em", color: K.muted,
        marginBottom: SPACE.xs }}>{t("factTitle")}</div>
      <FactNotes state={state} draft={draft} t={t} />
      <DataTable<FactField> tableId="tour-fact-draft" data={draft.fields} columns={columns} getRowId={f => f.field}
        searchable={false} paginate={false} compact />
      <SentWarning mark={draft.sent_for_approval} canPublish={canPublish} testId="fact-draft-sent-warning" />
      <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", marginTop: SPACE.sm }}>
        {canPublish ? (
          <Button variant="primary" disabled={publishOff} onClick={() => act("POST", t("factPublished"))}>
            {t("factPublish")}
          </Button>
        ) : null}
        {can(role, "content.write") ? (
          <Button variant="secondary" disabled={busy} onClick={() => discard()}>{t("factDiscard")}</Button>
        ) : null}
      </div>
      <div style={{ marginTop: SPACE.sm }}>
        <HandOver kind="facts" ids={{ tourId }} mark={draft.sent_for_approval} problem={draft.send_problem}
          canSend={mayHandOver(canEdit, canPublish, state.publish_refusal)} dirty={false} idle={!busy}
          onDone={() => reload()} testId="fact-draft-hand-over" />
      </div>
      {refusal && (
        <ApprovalNote code={refusal} serverMessage={state.publish_refusal_message} testId="fact-draft-approval-note" />
      )}
    </div>
  );
}
