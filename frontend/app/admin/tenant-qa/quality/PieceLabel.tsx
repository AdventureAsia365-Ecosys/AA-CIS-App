"use client";
// app/admin/tenant-qa/quality/PieceLabel.tsx — AA-791. The drawer's "Label" section: the caller's
// human verdict on one T9 piece (AA-783 criteria: as-is / light / heavy / reject, defects per class,
// minutes to fix, reason) and every other admin's label on it, for agreement.
//   GET  /admin/content-quality/pieces/{id}/label
//   POST /admin/content-quality/pieces/{id}/label  — one row per piece and labeller (re-save overwrites)
// Admin role only (the page, the BFF write rule and the backend all check). The backend answers 503
// until migration 231 (acp_shared.content_piece_label) is applied — shown as a plain note.
// Labels are admin data: they never reach the tenant.
// AA-923 WM-32 — the same form on a T2 tour version (TourVersionDrawer) and an A1 (S1) rewrite (the tour
// panel's Rewrite tab): SubjectLabelSection, backed by acp_shared.content_label (migration 315)
//   GET/POST /admin/content-quality/tour-versions/{id}/label
//   GET/POST /admin/content-quality/a1-content/{id}/label

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  K, ApiError, Badge, Button, apiGet, apiSend, useAdminIdentity, useT, useToast, Input, Select, Textarea,
  ChipButton, SPACE, TYPE,
} from "../../../_kit";
import { draftChanged } from "@/lib/draftChanged";
import { useReportUnsaved, type ReportUnsaved } from "../../_components/useUnsavedParts";
import {
  fmtTime, subjectLabelPath,
  type DefectLevel, type LabelSubjectType, type PieceDetail, type PieceLabel as Label, type PieceLabelBody,
  type PieceLabelValue, type PieceLabels, type SubjectLabels,
} from "./shared";
import { D } from "./drawer.messages";
import { DEFECT, DEFECT_LEVEL, LABEL_HINT, LABEL_NAME, STATUS } from "./messages";
import { useLookup } from "./useCqText";

const LABELS: PieceLabelValue[] = ["as_is", "light", "heavy", "reject"];
const DEFECTS = ["fact", "voice", "format", "ai_phrasing"] as const;
const LEVELS: DefectLevel[] = ["none", "light", "heavy"];
const EDITABLE = ["approved", "held"];
const TONE: Record<PieceLabelValue, "success" | "info" | "warning" | "danger"> = {
  as_is: "success", light: "info", heavy: "warning", reject: "danger",
};

export function LabelBadge({ label }: { label: PieceLabelValue }) {
  const name = useT(LABEL_NAME);
  return <Badge tone={TONE[label]} dot={false}>{name(label)}</Badge>;
}

const fieldStyle: React.CSSProperties = {
  fontSize: TYPE.caption, padding: `${SPACE.xs} ${SPACE.sm}`, border: `1px solid ${K.line}`, borderRadius: 6, background: K.card, color: K.ink,
};

// The form's working copy. `label` is null until the admin picks a verdict: an unlabelled piece
// starts with no verdict selected, so it cannot be saved as "As-is" by a stray click (S239).
type LabelDraft = Omit<PieceLabelBody, "label"> & { label: PieceLabelValue | null };

function draftFrom(mine: Label | null): LabelDraft {
  return {
    label: mine?.label ?? null, defects: { ...(mine?.defects ?? {}) },
    minutes_to_fix: mine?.minutes_to_fix ?? null, reason: mine?.reason ?? null,
  };
}

// The POST body, or null while no verdict is chosen (Save stays disabled).
function labelBodyFrom(d: LabelDraft): PieceLabelBody | null {
  if (!d.label) return null;
  return { ...d, label: d.label, reason: (d.reason ?? "").trim() || null };
}

/** Where the form saves and which cached queries a save refreshes. */
interface LabelTarget { path: string; queryKey: readonly unknown[]; invalidate?: readonly unknown[] }

function LabelForm({ target, mine, onUnsaved }: { target: LabelTarget; mine: Label | null; onUnsaved?: ReportUnsaved }) {
  const t = useT(D);
  const labelName = useT(LABEL_NAME);
  const labelHint = useT(LABEL_HINT);
  const defectName = useT(DEFECT);
  const level = useT(DEFECT_LEVEL);
  const toast = useToast();
  const qc = useQueryClient();
  const [d, setD] = useState<LabelDraft>(() => draftFrom(mine));
  const body = labelBodyFrom(d);
  const save = useMutation({
    mutationFn: (body: PieceLabelBody) =>
      apiSend<PieceLabels | SubjectLabels>(target.path, { body, admin: true }),
    onSuccess: (r) => {
      qc.setQueryData(target.queryKey, (old: PieceLabels | SubjectLabels | undefined) => ({ ...old, ...r }));
      if (target.invalidate) qc.invalidateQueries({ queryKey: target.invalidate });
      const saved = r.mine?.label ?? d.label;
      toast.success(saved ? t("labelledAs", labelName(saved)) : t("labelSaved"));
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : String(e), 8000),
  });
  const plain = (x: LabelDraft) => ({ ...x, reason: x.reason ?? "" });
  useReportUnsaved(onUnsaved, "label", draftChanged(plain(d), plain(draftFrom(mine))) && !save.isPending);
  const setDefect = (k: string, v: DefectLevel | "") => setD((x) => {
    const defects = { ...x.defects };
    if (v) defects[k] = v; else delete defects[k];
    return { ...x, defects };
  });

  return (
    <div data-testid="cq-label-form" style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      <div role="radiogroup" aria-label={t("labelSection")} style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap" }}>
        {LABELS.map((l) => {
          const on = d.label === l;
          return (
            <ChipButton key={l} role="radio" selected={on} size="sm" title={labelHint(l)}
                    testId={`cq-label-${l}`} onClick={() => setD((x) => ({ ...x, label: l }))}
                    style={{ borderRadius: 6, padding: `${SPACE.xs} ${SPACE.sm}`, whiteSpace: "normal", display: "block", textAlign: "left" }}>
              {labelName(l)}
              <span style={{ display: "block", fontSize: TYPE.caption, fontWeight: 400, color: K.muted }}>{labelHint(l)}</span>
            </ChipButton>
          );
        })}
      </div>
      <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
        {DEFECTS.map((k) => (
          <label key={k} style={{ display: "flex", gap: SPACE.xs, alignItems: "center", fontSize: TYPE.caption, color: K.body }}>
            {defectName(k)}
            <Select value={d.defects[k] ?? ""} onChange={(e) => setDefect(k, e.target.value as DefectLevel | "")}
                    aria-label={t("defectsAria", defectName(k))} style={fieldStyle}>
              <option value="">—</option>
              {LEVELS.map((v) => <option key={v} value={v}>{level(v)}</option>)}
            </Select>
          </label>
        ))}
        <label style={{ display: "flex", gap: SPACE.xs, alignItems: "center", fontSize: TYPE.caption, color: K.body }}>
          {t("minutesToFix")}
          <Input type="number" min={0} max={600} value={d.minutes_to_fix ?? ""} aria-label={t("minutesToFix")}
                 onChange={(e) => setD((x) => ({ ...x, minutes_to_fix: e.target.value === "" ? null : Math.max(0, Math.min(600, Math.round(Number(e.target.value)))) }))}
                 style={{ ...fieldStyle, width: 72 }} />
        </label>
      </div>
      <Textarea value={d.reason ?? ""} maxLength={4000} rows={2} aria-label={t("reasonAria")}
                placeholder={t("reasonPlaceholder")}
                onChange={(e) => setD((x) => ({ ...x, reason: e.target.value }))}
                style={{ ...fieldStyle, width: "100%", resize: "vertical", boxSizing: "border-box", fontFamily: "inherit" }} />
      <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center" }}>
        <span data-testid="cq-label-save">
          <Button size="sm" variant="primary" disabled={save.isPending || !body}
                  onClick={() => { if (body) save.mutate(body); }}>
            {save.isPending ? t("saving") : mine ? t("updateLabel") : t("saveLabel")}
          </Button>
        </span>
        {!body && <span data-testid="cq-label-pick-hint" style={{ fontSize: TYPE.caption, color: K.muted }}>{t("pickVerdict")}</span>}
        {mine && <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("savedAt", fmtTime(mine.labelled_at))}</span>}
      </div>
    </div>
  );
}

function LabelList({ labels, empty }: { labels: Label[]; empty: string }) {
  const t = useT(D);
  const defectName = useLookup(DEFECT);
  const level = useLookup(DEFECT_LEVEL);
  if (!labels.length) return <div style={{ fontSize: TYPE.caption, color: K.muted }}>{empty}</div>;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      {labels.map((l) => (
        <div key={l.labelled_by} style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center", fontSize: TYPE.caption, color: K.body }}>
          <LabelBadge label={l.label} />
          <span style={{ color: K.muted }}>{l.labelled_by.replace(/^admin:/, "")} · {fmtTime(l.labelled_at)}</span>
          {Object.entries(l.defects || {}).filter(([, v]) => v !== "none").map(([k, v]) => (
            <span key={k} style={{ color: K.muted }}>{defectName(k)}: {level(v)}</span>
          ))}
          {l.minutes_to_fix != null && <span style={{ color: K.muted }}>{t("minutes", l.minutes_to_fix)}</span>}
          {l.text_changed_since_label && <Badge tone="warning" dot={false}>{t("editedSince")}</Badge>}
          {l.reason && <span style={{ flexBasis: "100%", color: K.body }}>{l.reason}</span>}
        </div>
      ))}
    </div>
  );
}

/** The error / loading states every label section shares (503 until the label migration is applied). */
function LabelLoadState({ error }: { error: unknown }) {
  const t = useT(D);
  if (error) {
    const unavailable = error instanceof ApiError && error.status === 503;
    return (
      <div data-testid="cq-label-unavailable" style={{ fontSize: TYPE.caption, color: unavailable ? K.muted : K.danger }}>
        {error instanceof Error ? error.message : String(error)}
      </div>
    );
  }
  return <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("loading")}</div>;
}

/** The form (or why there is none), the "edited after your label" note and the other labellers. */
function LabelBody({ target, data, form, emptyText, onUnsaved }: {
  target: LabelTarget; data: PieceLabels | SubjectLabels; form: React.ReactNode | null; emptyText: string;
  onUnsaved?: ReportUnsaved;
}) {
  const t = useT(D);
  const others = data.labels.filter((l) => l.labelled_by !== data.mine?.labelled_by);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
      {form ?? <LabelForm key={data.mine?.labelled_at ?? "new"} target={target} mine={data.mine}
        onUnsaved={onUnsaved} />}
      {data.mine?.text_changed_since_label && (
        <div style={{ fontSize: TYPE.caption, background: K.amberSoft, padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: 6, color: K.ink }}>
          {t("editedAfterLabel")}
        </div>
      )}
      <div>
        <div style={{ fontSize: TYPE.caption, fontWeight: 600, marginBottom: SPACE.xs, color: K.ink }}>{t("otherLabellers", others.length)}</div>
        <LabelList labels={others} empty={emptyText} />
      </div>
    </div>
  );
}

export function PieceLabelSection({ piece, onUnsaved }: { piece: PieceDetail; onUnsaved?: ReportUnsaved }) {
  const t = useT(D);
  const status = useLookup(STATUS);
  const { isAdmin } = useAdminIdentity();
  const target: LabelTarget = {
    path: `/api/admin/content-quality/pieces/${piece.piece_id}/label`,
    queryKey: ["cq-piece-label", piece.piece_id], invalidate: ["cq-pieces"],
  };
  const { data, error, isLoading } = useQuery({
    queryKey: target.queryKey,
    queryFn: () => apiGet<PieceLabels>(target.path, { admin: true }),
    enabled: isAdmin,
    retry: false,
  });
  if (!isAdmin) return <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("onlyAdminLabel")}</div>;
  if (error || isLoading || !data) return <LabelLoadState error={error} />;
  const form = EDITABLE.includes(piece.status)
    ? null
    : <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("noFinalText", status(piece.status))}</div>;
  return <LabelBody target={target} data={data} form={form} emptyText={t("noLabels")} onUnsaved={onUnsaved} />;
}

/** AA-923 WM-32 — the label of one T2 tour version or one A1 (S1) rewrite, same form and rules as a T9 piece. */
export function SubjectLabelSection({ subjectType, subjectId, onUnsaved }: {
  subjectType: LabelSubjectType; subjectId: string; onUnsaved?: ReportUnsaved;
}) {
  const t = useT(D);
  const { isAdmin } = useAdminIdentity();
  const target: LabelTarget = {
    path: subjectLabelPath(subjectType, subjectId), queryKey: ["cq-subject-label", subjectType, subjectId],
  };
  const { data, error, isLoading } = useQuery({
    queryKey: target.queryKey,
    queryFn: () => apiGet<SubjectLabels>(target.path, { admin: true }),
    enabled: isAdmin,
    retry: false,
  });
  if (!isAdmin) return <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("onlyAdminTextLabel")}</div>;
  if (error || isLoading || !data) return <LabelLoadState error={error} />;
  const form = data.labellable
    ? null
    : <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("noFinishedText", data.status)}</div>;
  return (
    <div data-testid={`cq-subject-label-${subjectType}`}>
      <LabelBody target={target} data={data} form={form} emptyText={t("noTextLabels")} onUnsaved={onUnsaved} />
    </div>
  );
}
