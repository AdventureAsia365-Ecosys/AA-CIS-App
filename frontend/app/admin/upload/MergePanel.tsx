"use client";

// app/admin/upload/MergePanel.tsx — AA-1146 T1: the "Merge field by field" decision of a re-imported tour. Reads
// GET /api/admin/upload-staging/{staging_id}/merge-preview: fields nobody edited by hand take the sheet's value; each
// hand-edited field that differs is a choice (keep the hand edit, the default, or take the sheet's value); a reason is
// required. The parent sends {decision: "merge", resolutions, reason} with the other decisions. The merge becomes a
// draft of the tour's facts, published from the tour drawer (TourFactDraft.tsx); a field the role may not change (the
// price without reference_price.write, D5) keeps its value; a tour with a sheet draft waiting cannot take another.
// AA-1181: a tour made by hand in the content workspace never takes a sheet (409 fact_draft_hand_made): the panel says
// so in the reader's language and the merge is never ready (Confirm stays off until another decision is chosen).
// AA-1187: a row matched on Name + country with another Provider has the Provider among the choices (not a hand edit:
// "Keep the current value"), so a merge never changes the tour's operator without a person's choice.

import { useEffect, useState } from "react";
import { K, Badge, DataTable, Input, Select, useT, type ColumnDef, SPACE, TYPE } from "../../_kit";
import { D } from "../_components/tourDraft.messages";
import { FACT_DRAFT_HAND_MADE, refusalText } from "@/lib/factDraftErrors";
import { useReasonRule } from "../_components/usePageLimits";

interface MergeItem { field: string; current: unknown; incoming: unknown; hand_edited: boolean }
interface MergePreview {
  auto: MergeItem[]; conflicts: MergeItem[]; unchanged: string[]; read_only?: string[]; open_draft?: number | null;
}
export interface MergeChoice { resolutions: Record<string, "incoming" | "current">; reason: string; ready: boolean }

function show(v: unknown): string {
  if (v == null) return "—";
  const s = Array.isArray(v) ? v.join(" · ") : typeof v === "object" ? JSON.stringify(v) : String(v);
  return s.length > 240 ? s.slice(0, 240) + "…" : s;
}

const NOTHING_CHOSEN: MergeChoice = { resolutions: {}, reason: "", ready: false };

/** The choices a merge opens with: the ones made before, else the tour's value of every field. */
function openingChoice(preview: MergePreview, saved: MergeChoice): MergeChoice {
  const fields = (preview.conflicts || []).map((c) => [c.field, saved.resolutions[c.field] ?? "current"] as const);
  return { resolutions: Object.fromEntries(fields), reason: saved.reason, ready: saved.ready && !preview.open_draft };
}

export default function MergePanel({ stagingId, saved, onChange }: {
  stagingId: string;
  /** AA-1491: the choices made before the comparison was closed. */
  saved: MergeChoice;
  onChange: (choice: MergeChoice) => void;
}) {
  const t = useT(D);
  const rule = useReasonRule();
  const [preview, setPreview] = useState<MergePreview | null>(null);
  const [error, setError] = useState("");
  const [choices, setChoices] = useState<Record<string, "incoming" | "current">>({});
  const [reason, setReason] = useState(saved.reason);

  useEffect(() => {
    let alive = true;
    fetch(`/api/admin/upload-staging/${stagingId}/merge-preview`)
      .then(async r => {
        const body = await r.json().catch(() => ({}));
        if (!alive) return;
        if (!r.ok) {
          setError(refusalText(body, t("loadFailed"), { [FACT_DRAFT_HAND_MADE]: t("mergeHandMade") }));
          return;
        }
        setPreview(body);
        const opening = openingChoice(body, saved);
        setChoices(opening.resolutions);
        onChange(opening);
      })
      .catch(() => { if (alive) setError(t("loadFailed")); });
    return () => { alive = false; };
    // the parent's callback is read once per load (it changes on every parent render)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stagingId, t]);

  // Tell the parent on each change, from the event (no effect: an effect on the callback would loop).
  function emit(nextChoices: Record<string, "incoming" | "current">, nextReason: string) {
    const r = nextReason.trim();
    const ok = !!preview && !preview.open_draft && rule.ok(r);
    onChange({ resolutions: nextChoices, reason: r, ready: ok });
  }

  if (error) return <div style={{ padding: `${SPACE.sm} ${SPACE.lg}`, fontSize: TYPE.caption, color: K.danger }}>{error}</div>;
  if (!preview) return <div style={{ padding: `${SPACE.sm} ${SPACE.lg}`, fontSize: TYPE.caption, color: K.muted }}>{t("mergeLoading")}</div>;
  if (preview.open_draft) {
    return <div style={{ padding: `${SPACE.sm} ${SPACE.lg}`, fontSize: TYPE.caption, color: K.danger }}>{t("mergeOpenDraft")}</div>;
  }
  const readOnly = new Set(preview.read_only ?? []);

  const columns: ColumnDef<MergeItem, unknown>[] = [
    { id: "field", header: "", accessorFn: (c) => c.field,
      cell: ({ row: { original: c } }) => <Badge tone="warning">{c.field}</Badge> },
    { id: "incoming", header: t("incoming"), accessorFn: (c) => show(c.incoming) },
    { id: "current", header: t("current"), accessorFn: (c) => show(c.current) },
    { id: "choice", header: "", accessorFn: (c) => choices[c.field] || "current",
      cell: ({ row: { original: c } }) => (
        <Select value={choices[c.field] || "current"} disabled={readOnly.has(c.field)}
          title={readOnly.has(c.field) ? t("mergePriceKept") : undefined}
          onChange={e => {
            const next = { ...choices, [c.field]: e.target.value as "incoming" | "current" };
            setChoices(next);
            emit(next, reason);
          }}>
          <option value="current">{t(c.hand_edited ? "keepCurrent" : "keepCurrentValue")}</option>
          <option value="incoming">{t("takeIncoming")}</option>
        </Select>
      ) },
  ];
  return (
    <div style={{ padding: `${SPACE.sm} ${SPACE.lg}`, borderTop: `1px solid ${K.line}` }}>
      <div style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.12em", color: K.muted,
        marginBottom: SPACE.xs }}>{t("mergeTitle")}</div>
      <div style={{ fontSize: TYPE.caption, color: K.muted, marginBottom: SPACE.xs }}>{t("mergeIsDraft")}</div>
      {readOnly.size > 0 && <div style={{ fontSize: TYPE.caption, color: K.muted, marginBottom: SPACE.xs }}>{t("mergePriceKept")}</div>}
      {preview.auto.length + preview.conflicts.length === 0 && (
        <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("mergeNone")}</div>
      )}
      {preview.auto.length > 0 && (
        <div style={{ fontSize: TYPE.caption, color: K.muted, marginBottom: SPACE.xs }}>
          {t("mergeAuto", preview.auto.length)}: {preview.auto.map(a => a.field).join(", ")}
        </div>
      )}
      {preview.conflicts.length > 0 && (
        <>
          <div style={{ fontSize: TYPE.caption, color: K.muted, marginBottom: SPACE.xs }}>{t("mergeConflicts", preview.conflicts.length)}</div>
          <DataTable<MergeItem>
            tableId="upload-merge-conflicts"
            data={preview.conflicts}
            columns={columns}
            getRowId={(c) => c.field}
            searchable={false}
            paginate={false}
            compact
          />
        </>
      )}
      <div style={{ marginTop: SPACE.sm }}>
        <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, marginBottom: SPACE.xs }}>{t("mergeReason")}</div>
        <Input value={reason} onChange={e => { setReason(e.target.value); emit(choices, e.target.value); }}
          maxLength={500} style={{ width: "100%" }}
          placeholder={t("reasonHint", rule.range)} />
      </div>
    </div>
  );
}

/** The merge panel of one staged row, shown while its decision is "merge" and it is not sent yet. */
export function MergeSlot({ stagingId, open, done, saved, onChange }: {
  stagingId: string; open: boolean; done: boolean; saved?: MergeChoice; onChange: (choice: MergeChoice) => void;
}) {
  if (!open || done) return null;
  return <MergePanel stagingId={stagingId} saved={saved ?? NOTHING_CHOSEN} onChange={onChange} />;
}
