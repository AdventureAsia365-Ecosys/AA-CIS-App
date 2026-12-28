"use client";
// app/admin/places/cards/PlaceCardFactsDrawer.tsx — AA-774 (S235). Correct one place card's facts (AA-1039: moved
// from Content quality with the Cards tab):
// per fact a kind select + text, or Drop; one Save with a required reason →
// PATCH /admin/content-quality/place-cards/{id}/facts (admin role only, audited with before/after).
// A fact whose kind is visiting / practical stays on the card but is not shown to the T9 writer.
// Each edit sends the text the admin loaded (expected_text): a card changed meanwhile answers 409.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  K, ApiError, Badge, Button, Drawer, apiGet, apiSend, useAdminIdentity, useT, useToast, useUnsavedClose, Input, Select, Textarea, SPACE,
  TYPE,
} from "../../../_kit";
import type { FactEdit, PlaceCardDetail, PlaceCardFactRow } from "./shared";
import { FD } from "./messages";
import { useReasonRule } from "../../_components/usePageLimits";
import { useReportUnsaved, useUnsavedParts, type ReportUnsaved } from "../../_components/useUnsavedParts";

const fieldStyle: React.CSSProperties = {
  fontSize: TYPE.small, padding: `${SPACE.xs} ${SPACE.sm}`, border: `1px solid ${K.line}`, borderRadius: 6, background: K.card,
  color: K.ink3, width: "100%", boxSizing: "border-box", fontFamily: "inherit",
};

interface Draft { kind: string; text: string; drop: boolean }

function editsFrom(rows: PlaceCardFactRow[], drafts: Record<number, Draft>): FactEdit[] {
  const out: FactEdit[] = [];
  for (const r of rows) {
    const d = drafts[r.index];
    if (!d) continue;
    if (d.drop) { out.push({ index: r.index, drop: true, expected_text: r.text }); continue; }
    const e: FactEdit = { index: r.index, expected_text: r.text };
    if (d.kind !== r.kind) e.kind = d.kind;
    if (d.text.trim() !== r.text) e.text = d.text.trim();
    if (e.kind !== undefined || e.text !== undefined) out.push(e);
  }
  return out;
}

const unsavedFacts = (edits: FactEdit[], reason: string, saving: boolean) => !saving && (edits.length > 0 || !!reason.trim());

function FactsForm({ card, onUnsaved, onSaved }: {
  card: PlaceCardDetail; onUnsaved: ReportUnsaved; onSaved: (c: PlaceCardDetail) => void;
}) {
  const t = useT(FD);
  const rule = useReasonRule();
  const toast = useToast();
  const qc = useQueryClient();
  const { isAdmin } = useAdminIdentity();
  const [drafts, setDrafts] = useState<Record<number, Draft>>({});
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const draftOf = (r: PlaceCardFactRow): Draft => drafts[r.index] ?? { kind: r.kind, text: r.text, drop: false };
  const set = (r: PlaceCardFactRow, patch: Partial<Draft>) =>
    setDrafts((d) => ({ ...d, [r.index]: { ...draftOf(r), ...patch } }));
  const edits = editsFrom(card.fact_rows, drafts);
  const emptyText = card.fact_rows.some((r) => { const d = draftOf(r); return !d.drop && !d.text.trim(); });
  const save = useMutation({
    mutationFn: () => apiSend<PlaceCardDetail>(`/api/admin/content-quality/place-cards/${card.card_id}/facts`,
      { method: "PATCH", body: { edits, reason: reason.trim() }, admin: true }),
    onSuccess: (c) => {
      toast.success(t("savedFacts", edits.length));
      setDrafts({}); setReason(""); setError(null);
      onSaved(c);
    },
    onError: (e) => {
      setError(e instanceof Error ? e.message : String(e));
      if (e instanceof ApiError && e.status === 409) qc.invalidateQueries({ queryKey: ["cq-card", card.card_id] });
    },
  });
  useReportUnsaved(onUnsaved, "facts", unsavedFacts(edits, reason, save.isPending));
  const canSave = isAdmin && edits.length > 0 && !emptyText && rule.ok(reason) && !save.isPending;

  if (!card.fact_rows.length) return <div style={{ fontSize: TYPE.small, color: K.muted }}>{t("noFacts")}</div>;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
      <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("factsHelp")}</div>
      {card.fact_rows.map((r) => {
        const d = draftOf(r);
        const changed = edits.some((e) => e.index === r.index);
        return (
          <div key={r.index} style={{ border: `1px solid ${changed ? K.accent : K.line}`, borderRadius: 8, padding: SPACE.sm,
                                      display: "flex", flexDirection: "column", gap: SPACE.xs, opacity: d.drop ? 0.55 : 1 }}>
            <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
              <span style={{ fontSize: TYPE.caption, color: K.muted }}>#{r.index + 1}</span>
              <Select value={d.kind} disabled={d.drop || !isAdmin} onChange={(e) => set(r, { kind: e.target.value })}
                      aria-label={t("kindAria", r.index + 1)} style={{ ...fieldStyle, width: "auto" }}>
                {card.fact_kinds.map((k) => <option key={k} value={k}>{k}</option>)}
              </Select>
              <Badge tone={r.in_writer_seed ? "success" : "neutral"} dot={false}>
                {r.in_writer_seed ? t("inWriterSeed") : t("adminOnly")}
              </Badge>
              <span style={{ flex: 1 }} />
              <Button size="sm" variant={d.drop ? "secondary" : "danger"} disabled={!isAdmin}
                      onClick={() => set(r, { drop: !d.drop })}>{d.drop ? t("keep") : t("drop")}</Button>
            </div>
            <Textarea value={d.text} disabled={d.drop || !isAdmin} rows={Math.min(8, Math.max(3, Math.ceil(d.text.length / 60)))} maxLength={600}
                      onChange={(e) => set(r, { text: e.target.value })} aria-label={t("textAria", r.index + 1)}
                      style={{ ...fieldStyle, resize: "vertical", textDecoration: d.drop ? "line-through" : "none" }} />
          </div>
        );
      })}
      <label style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, fontSize: TYPE.caption, color: K.ink3 }}>
        {t("factReason")} · {rule.range}
        <Input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} disabled={!isAdmin}
               placeholder={t("factReasonPlaceholder")} style={fieldStyle} />
      </label>
      {emptyText && <div role="alert" style={{ fontSize: TYPE.caption, color: K.danger }}>{t("factEmpty")}</div>}
      {error && <div role="alert" style={{ fontSize: TYPE.caption, color: K.danger }}>{t("couldNotSave", error)}</div>}
      {!isAdmin && <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("onlyAdminFacts")}</div>}
      <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
        <Button variant="primary" size="sm" disabled={!canSave} onClick={() => { setError(null); save.mutate(); }}>
          {save.isPending ? t("saving") : edits.length ? t("saveN", edits.length) : t("save")}
        </Button>
        <Button size="sm" variant="ghost" disabled={!edits.length || save.isPending}
                onClick={() => { setDrafts({}); setError(null); }}>{t("reset")}</Button>
      </div>
    </div>
  );
}

export default function PlaceCardFactsDrawer({ cardId, onClose }: { cardId: string; onClose: () => void }) {
  const t = useT(FD);
  const qc = useQueryClient();
  const key = ["cq-card", cardId];
  const { parts, report } = useUnsavedParts();
  const { ifClean, unsavedDialog } = useUnsavedClose(parts.size > 0);
  const { data, isLoading, error } = useQuery({
    queryKey: key,
    queryFn: () => apiGet<PlaceCardDetail>(`/api/admin/content-quality/place-cards/${cardId}`, { admin: true }),
  });
  const title = data ? `${data.display_name} — ${[data.locality, data.region, data.country].filter(Boolean).join(", ")}` : t("placeCard");
  return (
    <Drawer open onClose={() => ifClean(onClose)} title={title} width={640}>
      {isLoading && <div style={{ fontSize: TYPE.small, color: K.muted }}>{t("loading")}</div>}
      {error && <div role="alert" style={{ fontSize: TYPE.small, color: K.danger }}>{t("couldNotLoadCard", String(error))}</div>}
      {data && (
        <FactsForm key={data.updated_at} card={data} onUnsaved={report} onSaved={(c) => {
          qc.setQueryData(key, c);
          qc.invalidateQueries({ queryKey: ["cq-cards"] });
        }} />
      )}
      {unsavedDialog}
    </Drawer>
  );
}
