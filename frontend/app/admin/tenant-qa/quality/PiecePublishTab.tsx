"use client";
// app/admin/tenant-qa/quality/PiecePublishTab.tsx — AA-1309: the drawer's Publish tab: where the piece stands with its
// post, the live link, and "Mark unpublished in AA".
//
// The action changes AA's record only (AA-986, ADR 0015 Q3): the post stays on the tenant's WordPress site or Facebook
// Page, and the portal then no longer offers the tenant its own removal. A live post about a tour AA no longer serves is
// refused by the API (tenant_removes_post): the tenant removes that one from the portal. The confirm says so.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { can } from "@/lib/rbac";
import {
  Badge, Button, K, SPACE, TYPE, useAdminIdentity, useConfirm, useFormat, useT, type Tone, Callout,
} from "../../../_kit";
import { DrawerSection, ERROR_GAP, Muted } from "./pieceParts";
import { pieceTraceKey, usePieceTrace, type PieceTrace } from "./pieceTrace";
import type { PieceDetail } from "./shared";
import { useLookup } from "./useCqText";
import { PUBLISH_STATE, W } from "./workspace.messages";

const STATE_TONE: Record<PieceTrace["publish_status"], Tone> = { published: "success", pending_publish: "warning", "n/a": "neutral" };

async function markUnpublished(publishId: string): Promise<void> {
  const res = await fetch(`/api/admin/a4/publish-log/${publishId}/unpublish`, { method: "POST" });
  if (res.ok) return;
  const body = await res.json().catch(() => null) as { detail?: unknown } | null;
  const detail = typeof body?.detail === "string" ? body.detail.replace(/^tenant_removes_post:\s*/, "") : "";
  throw new Error(detail || `HTTP ${res.status}`);
}

function UnpublishButton({ pieceId, publishId }: { pieceId: string; publishId: string }) {
  const w = useT(W);
  const qc = useQueryClient();
  const { confirm, confirmDialog } = useConfirm();
  const m = useMutation({
    mutationFn: () => markUnpublished(publishId),
    onSuccess: async () => {
      await Promise.all([pieceTraceKey(pieceId), ["cq-piece", pieceId], ["cq-pieces"]]
        .map((queryKey) => qc.invalidateQueries({ queryKey })));
    },
  });
  const ask = async () => {
    const ok = await confirm({ title: w("confirmUnpublish"), consequence: w("unpublishConsequence"),
      confirmLabel: w("markUnpublished"), destructive: true });
    if (ok) m.mutate();
  };
  return (
    <div style={{ marginTop: SPACE.md }}>
      {confirmDialog}
      {m.isError && <Callout tone="danger" role="alert" testId="content-trace-unpublish-error" style={ERROR_GAP}>{m.error.message}</Callout>}
      <Button size="sm" variant="danger" onClick={() => { void ask(); }} disabled={m.isPending}>
        {m.isPending ? w("marking") : w("markUnpublished")}
      </Button>
    </div>
  );
}

function PublishRecord({ pieceId, trace }: { pieceId: string; trace: PieceTrace }) {
  const w = useT(W);
  const state = useLookup(PUBLISH_STATE);
  const { formatDateTime } = useFormat();
  // the API's own rule for this action (a4.unpublish); a reader without it sees the record only
  const canUnpublish = can(useAdminIdentity().role, "a4.unpublish");
  return (
    <>
      <div style={{ fontSize: TYPE.small, color: K.body, display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm }}>
        <Badge tone={STATE_TONE[trace.publish_status]}>{state(trace.publish_status)}</Badge>
        {trace.publish_external_url && (
          <a href={trace.publish_external_url} target="_blank" rel="noreferrer" style={{ color: K.accentDeep }}>{w("viewPost")}</a>
        )}
        {trace.publish_published_at && <span>{w("publishedAt", formatDateTime(trace.publish_published_at))}</span>}
      </div>
      {canUnpublish && trace.publish_status === "published" && trace.publish_id && (
        <UnpublishButton pieceId={pieceId} publishId={trace.publish_id} />
      )}
    </>
  );
}

/** What the piece itself says about its delivery: all a reader without the publish record sees, as before. `recorded`:
 *  the publish record above already gives the publish date. */
function Delivered({ piece: p, recorded }: { piece: PieceDetail; recorded: boolean }) {
  const w = useT(W);
  const { formatDateTime } = useFormat();
  const copy = p.tenant_copy;
  const lines = [
    !recorded && copy?.published_at && w("publishedAt", formatDateTime(copy.published_at)),
    copy?.exported_at && w("exportedAt", formatDateTime(copy.exported_at)),
  ].filter(Boolean);
  if (recorded && lines.length === 0) return null;
  return <Muted>{lines.length ? lines.join(" · ") : w("notDelivered")}</Muted>;
}

export function PiecePublishTab({ piece: p }: { piece: PieceDetail }) {
  const w = useT(W);
  const { trace, loading, error } = usePieceTrace(p.piece_id);
  return (
    <DrawerSection title={w("publishTitle")}>
      {error && <Callout tone="danger" role="alert" style={ERROR_GAP}>{w("publishError", error)}</Callout>}
      {loading && <Muted>{w("loadingTrace")}</Muted>}
      {trace && <PublishRecord pieceId={p.piece_id} trace={trace} />}
      <div style={{ marginTop: SPACE.sm }}><Delivered piece={p} recorded={Boolean(trace?.publish_published_at)} /></div>
    </DrawerSection>
  );
}
