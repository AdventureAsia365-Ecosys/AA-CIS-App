"use client";
// app/admin/tenant-qa/quality/PieceDrawer.tsx — AA-769. One T9 piece as the admin sees it: the final
// text with every flagged sentence highlighted (red = blocking gate, amber = warning), the gate
// ledger, what the writer was given (seed, place background, facts, brand pack, angle), the attempt
// history and the LLM cost by stage. None of this reaches the tenant (AA-770).
// S234: each flagged sentence can be cut or rewritten by an admin (SentenceActions.tsx).
// AA-791: a "Label" section (PieceLabel.tsx) and, per failed attempt, the gates that failed in it
// (repair_log[].gate_ledger, kept for pieces written after AA-791).
// AA-863: a "Slate seed" line — the frozen seed atom's place · country and a mismatch badge.
// AA-779 (S245): "Search questions" — the real questions the blog writer got and where each final FAQ
// question came from (Segment match / place PAA / tour PAA, or `writer` = made up). Admin only.
// AA-924 PR2: per-violation severity. Each failed gate lists its findings with their own blocking / warning badge
// (a merged F2_lexicon / F15_voice entry also names the legacy gate that found each one); highlights and the
// attempt history read the finding's severity, not the entry's.
// AA-1309: the drawer has four tabs (Text, Lineage, Gates, Publish), kept in the URL; the lineage, the retry reasons and
// the publish record came from the Content Trace page. The tabs are PieceTextTab / PieceLineageTab / PieceGatesTab /
// PiecePublishTab; the held reason and the older-copy notice stay above them on every tab.

import { useQuery } from "@tanstack/react-query";
import {
  Drawer, K, SPACE, StatusBadge, TYPE, Tabs, apiGet, formatUsd, useFormat, useT, useUnsavedClose, Callout,
} from "../../../_kit";
import { useUnsavedParts, type ReportUnsaved } from "../../_components/useUnsavedParts";
import { useChannelLabel } from "../_filters";
import { D } from "./drawer.messages";
import { STATUS } from "./messages";
import { PieceGatesTab } from "./PieceGatesTab";
import { PieceLineageTab } from "./PieceLineageTab";
import { PiecePublishTab } from "./PiecePublishTab";
import { PieceTextTab } from "./PieceTextTab";
import { ERROR_GAP, Muted } from "./pieceParts";
import { TenantCopyNotice } from "./SentenceActions";
import type { PieceDetail } from "./shared";
import { useLookup } from "./useCqText";
import { W } from "./workspace.messages";

const PARTS = { text: PieceTextTab, lineage: PieceLineageTab, gates: PieceGatesTab, publish: PiecePublishTab } as const;
export type PiecePart = keyof typeof PARTS;

/** The tab of the URL's `part` key; Text for none or an unknown one. */
export function piecePart(value: string): PiecePart {
  return Object.hasOwn(PARTS, value) ? (value as PiecePart) : "text";
}

const PIECE_BADGE: Record<string, string> = { held: "failed", approved: "succeeded", processing: "running" };

function PieceHeader({ piece: p }: { piece: PieceDetail }) {
  const t = useT(D);
  const status = useLookup(STATUS);
  const channel = useChannelLabel();
  const { formatDateTime } = useFormat();
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      <span>{p.seo_title || p.angle_name || t("piece")}</span>
      <span style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs, alignItems: "center", fontSize: TYPE.caption, fontWeight: 400, color: K.muted }}>
        <StatusBadge status={PIECE_BADGE[p.status] ?? p.status} label={status(p.status)} />
        {p.tenant_name}{t("pieceMeta", channel(p.channel), p.attempt_number)} · {formatUsd(p.cost_usd, { form: "unit" })} · {formatDateTime(p.created_at)}
      </span>
    </div>
  );
}

function PieceBody({ piece: p, part, onPart, onUnsaved }: {
  piece: PieceDetail; part: PiecePart; onPart: (p: PiecePart) => void; onUnsaved: ReportUnsaved;
}) {
  const t = useT(D);
  const w = useT(W);
  const Part = PARTS[part];
  const tabs = [
    { key: "text", label: w("tabText") }, { key: "lineage", label: w("tabLineage") },
    { key: "gates", label: w("tabGates") }, { key: "publish", label: w("tabPublish") },
  ];
  return (
    <>
      <TenantCopyNotice copy={p.tenant_copy} what="piece" />
      {p.held_reason && (
        <div style={{ fontSize: TYPE.small, background: K.dangerSoft, borderRadius: 8, padding: SPACE.sm, color: K.ink, marginBottom: SPACE.md, overflowWrap: "anywhere" }}>
          <b>{t("heldLead")}</b> {p.held_reason}
        </div>
      )}
      <Tabs variant="underline" tabs={tabs} active={part} onChange={(k) => onPart(piecePart(k))} ariaLabel={t("piece")}
        testId="cq-piece-tabs" />
      <div data-testid={`cq-piece-part-${part}`} style={{ marginTop: SPACE.lg }}><Part piece={p} onUnsaved={onUnsaved} /></div>
    </>
  );
}

export default function PieceDrawer({ pieceId, part, onPart, onClose }: {
  pieceId: string; part: PiecePart; onPart: (p: PiecePart) => void; onClose: () => void;
}) {
  const t = useT(D);
  const { data: p, isError, error } = useQuery({
    queryKey: ["cq-piece", pieceId],
    queryFn: () => apiGet<PieceDetail>(`/api/admin/content-quality/pieces/${pieceId}`, { admin: true }),
  });
  // The Text tab holds a sentence being rewritten and the label form: both go away with the tab too.
  const { parts, report } = useUnsavedParts();
  const { ifClean, unsavedDialog } = useUnsavedClose(parts.size > 0);
  return (
    <Drawer open onClose={() => ifClean(onClose)} title={p ? <PieceHeader piece={p} /> : t("loading")} width={860}>
      {isError && <Callout tone="danger" role="alert" style={ERROR_GAP}>{t("couldNotLoadPiece", error instanceof Error ? error.message : String(error))}</Callout>}
      {!p && !isError && <Muted>{t("loading")}</Muted>}
      {p && <PieceBody piece={p} part={part} onPart={(k) => ifClean(() => onPart(k))} onUnsaved={report} />}
      {unsavedDialog}
    </Drawer>
  );
}
