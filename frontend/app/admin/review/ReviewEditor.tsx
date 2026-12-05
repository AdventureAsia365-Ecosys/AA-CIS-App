"use client";
// app/admin/review/ReviewEditor.tsx
// AA-662 PR 2 — the expanded editor for one review-queue row.
// AA-1376 / AA-1377 (S305): the editor reads the review's CURRENT text from GET /admin/review-queue/{id}/findings
// (the person's edited copy when one is saved, else the AI version), shows the itinerary day by day (only the days to
// fix, highlighted; ReviewDays.tsx) and saves into an edited copy of the review's version (the draft save: a new human
// version, the AI version is kept). Publish to Master sends the copy live through structural checks only, no AI
// re-check, while the setting allows it; otherwise the copy's checks run first, then it is published.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Save, Send, ShieldCheck } from "lucide-react";
import { useState } from "react";
import {
  K, mono, sans, AiNotice, Badge, Button, Checkbox, useT, Input, Textarea, Spinner, useToast, SPACE, TYPE, space,
} from "../../_kit";
import { FIELD, M } from "./messages";
import { D, CONFIRM_KEYS } from "./days.messages";
import { ClaimChecks } from "./ClaimChecks";
import { ReviewDays, FindingList } from "./ReviewDays";
import { inMetaBand } from "@/lib/qualityThresholds";
import { useSeoBands } from "../_components/useQualityThresholds";
import { AREA_FIELDS, LIST_FIELDS, TEXT_FIELDS, draftToPatchValue, toDraft, type ReviewItem } from "./reviewModel";
import {
  fetchReviewFindings, pollJob, publishCheckedDraft, publishReview, saveReviewDraft, startRevalidate,
} from "./reviewApi";
import { canPublish, confirmCodes, draftFields, type ReviewFinding, type ReviewWorkspace } from "@/lib/reviewDays";

function FieldLabel({ field, findings }: { field: string; findings: ReviewFinding[] }) {
  const fieldName = useT(FIELD);
  const failed = findings.some((f) => f.severity === "block");
  return (
    <div style={{ marginBottom: SPACE.xs }}>
      <span
        style={{
          fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em",
          color: failed ? K.danger : K.neutralFg,
        }}
      >
        {field in FIELD.en ? fieldName(field as keyof typeof FIELD.en) : field}
      </span>
      <FindingList findings={findings} />
    </div>
  );
}

function boxStyle(failed: boolean): React.CSSProperties {
  return {
    width: "100%", boxSizing: "border-box", fontFamily: sans, fontSize: TYPE.small, color: K.body,
    padding: `${SPACE.sm} ${SPACE.sm}`, borderRadius: 6, background: K.card, lineHeight: 1.6,
    border: `1px solid ${failed ? K.dangerBorder : K.line}`, outline: "none", resize: "vertical",
  };
}

export function ReviewEditor({
  item,
  onSaved,
  readOnly = false,
  canLabel = false,
  canPublish: mayPublish = false,
}: {
  item: ReviewItem;
  onSaved: (id: string) => void;
  /** Kept for the page's wiring; the per-day editor reports through onSaved. */
  onRevalidated?: (id: string, passed: boolean | null) => void;
  /** AA-878 — the read-only viewer: no Save / Publish (the BFF and the backend refuse them anyway). */
  readOnly?: boolean;
  /** AA-845 — may mark sentences unsupported in the Source check (review.act). */
  canLabel?: boolean;
  /** AA-1377 — may publish (the roles that approve: review.act or content.publish). */
  canPublish?: boolean;
}) {
  const t = useT(D);
  const key = ["review-findings", item.id];
  const { data, isLoading, isError, refetch } = useQuery({ queryKey: key, queryFn: () => fetchReviewFindings(item.id) });
  if (isLoading) {
    return (
      <div style={{ padding: `${SPACE.lg} ${space(5)}`, display: "flex", gap: SPACE.sm, alignItems: "center", color: K.muted }}>
        <Spinner size={14} /> <span style={{ fontSize: TYPE.small }}>{t("loading")}</span>
      </div>
    );
  }
  if (isError || !data) {
    return (
      <div role="alert" style={{ padding: `${SPACE.lg} ${space(5)}`, fontSize: TYPE.small, color: K.danger }}>
        {t("loadFailed")}{" "}
        <Button variant="ghost" size="sm" onClick={() => refetch()}>{t("retry")}</Button>
      </div>
    );
  }
  // A new text (saved copy, published) remounts the form with fresh state; no reset-in-effect (React Compiler rule).
  return (
    <WorkspaceForm
      key={`${data.text_from}:${data.text_sha}`}
      ws={data}
      item={item}
      readOnly={readOnly || !!data.draft_conflict}
      canLabel={canLabel}
      mayPublish={mayPublish}
      onChanged={async () => {
        onSaved(item.id);
        await refetch();
      }}
      queryKey={key}
    />
  );
}

function WorkspaceForm({ ws, item, readOnly, canLabel, mayPublish, onChanged, queryKey }: {
  ws: ReviewWorkspace; item: ReviewItem; readOnly: boolean; canLabel: boolean; mayPublish: boolean;
  onChanged: () => Promise<void>; queryKey: string[];
}) {
  const t = useT(D);
  const tm = useT(M);
  const seo = useSeoBands();
  const toast = useToast();
  const qc = useQueryClient();
  const [plain, setPlain] = useState<Record<string, string>>(() => toDraft(ws.fields));
  const [plainDirty, setPlainDirty] = useState<Set<string>>(new Set());
  const [edits, setEdits] = useState<Record<number, string>>({});
  const [reason, setReason] = useState<string>(ws.draft?.reason || t("reasonDefault"));
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<"save" | "publish" | "checks" | null>(null);
  const [checks, setChecks] = useState<boolean | null>(null);
  const dirty = plainDirty.size > 0 || Object.keys(edits).length > 0;
  const reasonOk = reason.trim().length >= 3 && reason.trim().length <= 500;
  const byField = (f: string) => ws.findings.filter((x) => x.field === f);
  const codes = confirmCodes(ws.findings);
  const hasBlock = ws.findings.some((f) => f.severity === "block");

  function setField(f: string, v: string) {
    setPlain((d) => ({ ...d, [f]: v }));
    setPlainDirty((s) => new Set(s).add(f));
  }

  async function save() {
    if (!reasonOk) {
      toast.error(t("reasonShort"));
      return;
    }
    const body: Record<string, unknown> = {};
    for (const f of plainDirty) body[f] = draftToPatchValue(f, plain[f]);
    setBusy("save");
    try {
      await saveReviewDraft(item.raw.tour_id, ws.version.version_num, draftFields(ws, edits, body), reason.trim());
      toast.success(t("saved"));
      await onChanged();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t("saveFailed"));
    } finally {
      setBusy(null);
    }
  }

  async function publish() {
    setBusy("publish");
    try {
      if (ws.human_attest_publish) await publishReview(ws.review_id, ws.text_sha, [...ticked]);
      else await publishCheckedDraft(ws.tour_id);
      toast.success(t("published"));
      qc.removeQueries({ queryKey });
      await onChanged();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t("publishFailed"));
      await onChanged();
    } finally {
      setBusy(null);
    }
  }

  async function runChecks() {
    if (!ws.draft) return;
    setBusy("checks");
    try {
      const { job_id } = await startRevalidate(ws.tour_id, ws.draft.id, () => t("checksError"));
      const outcome = await pollJob(job_id);
      const after = await fetchReviewFindings(ws.review_id);
      const passed = outcome === "succeeded" && after.draft?.checks_passed === true;
      setChecks(passed);
      if (passed) toast.success(t("checksPassed"));
      else toast.error(t("checksFailed"));
    } catch (e) {
      toast.error(e instanceof Error ? e.message : t("checksError"));
    } finally {
      setBusy(null);
    }
  }

  const publishReady = ws.human_attest_publish
    ? canPublish(ws, ticked, dirty)
    : !!ws.draft && !dirty && (checks === true || ws.draft.checks_passed === true);

  return (
    <div style={{ borderTop: `1px solid ${K.line}`, padding: `${SPACE.lg} ${space(5)}`, background: K.bg }}>
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, marginBottom: SPACE.md, flexWrap: "wrap" }}>
        <Badge tone={ws.draft ? "accent" : "neutral"}>
          {ws.draft ? t("textFromDraft", ws.draft.version_num) : t("textFromVersion")}
        </Badge>
        <div style={{ flex: 1 }} />
        {readOnly ? (
          <span style={{ fontSize: TYPE.caption, color: K.muted }}>{tm("viewOnly")}</span>
        ) : (
          <Button variant="ghost" size="sm" disabled={busy !== null || !dirty || !reasonOk} onClick={save}>
            {busy === "save" ? <Spinner size={12} color="currentColor" /> : <Save size={12} />} {t("saveCopy")}
          </Button>
        )}
      </div>

      {ws.draft_conflict && (
        <div role="status" style={{ fontSize: TYPE.caption, padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: 6,
          marginBottom: SPACE.md, background: K.amberSoft, color: K.ink }}>
          {t("draftConflict", ws.draft_conflict.version_num, ws.draft_conflict.base_version_num)}
        </div>
      )}

      {!readOnly && (
        <div style={{ marginBottom: SPACE.md }}>
          <label htmlFor={`reason-${item.id}`} style={{ display: "block", fontSize: TYPE.caption, color: K.muted, marginBottom: SPACE["2xs"] }}>
            {t("reasonLabel")}
          </label>
          <Input id={`reason-${item.id}`} value={reason} invalid={!reasonOk} maxLength={500}
            onChange={(e) => setReason(e.target.value)} />
        </div>
      )}

      {ws.notes.length > 0 && (
        <div style={{ marginBottom: SPACE.md, fontSize: TYPE.caption, color: K.body }}>
          <div style={{ fontWeight: 600, color: K.ink }}>{t("aiNotes")}</div>
          <ul style={{ margin: `${SPACE["2xs"]} 0 0`, paddingLeft: SPACE.lg }}>
            {ws.notes.map((n, i) => <li key={i} style={{ overflowWrap: "anywhere" }}>{n}</li>)}
          </ul>
        </div>
      )}

      {/* AA-1033: the reviewer edits AI-written text here; the kit staff notice sits above it. */}
      <AiNotice style={{ marginBottom: SPACE.md }} />

      <div style={{ marginBottom: space(5) }}>
        <ReviewDays
          ws={ws}
          edits={edits}
          readOnly={readOnly}
          onEdit={(i, v) => setEdits((e) => ({ ...e, [i]: v }))}
          onUndo={(i) => setEdits((e) => {
            const next = { ...e };
            delete next[i];
            return next;
          })}
        />
      </div>

      <ClaimChecks reviewId={item.id} canLabel={canLabel} />

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 260px), 1fr))", gap: `${SPACE.md} ${space(5)}` }}>
        {TEXT_FIELDS.map((f) => (
          <div key={f} style={{ gridColumn: f === "seo_title" ? "1 / -1" : "auto" }}>
            <FieldLabel field={f} findings={byField(f)} />
            <Input value={plain[f]} readOnly={readOnly} onChange={(e) => setField(f, e.target.value)}
              style={boxStyle(byField(f).some((x) => x.severity === "block"))} />
          </div>
        ))}
        {AREA_FIELDS.map((f) => (
          <div key={f} style={{ gridColumn: "1 / -1" }}>
            <FieldLabel field={f} findings={byField(f)} />
            <Textarea value={plain[f]} readOnly={readOnly} onChange={(e) => setField(f, e.target.value)}
              rows={f === "aa_summary" || f === "aa_description" ? 4 : 2}
              style={boxStyle(byField(f).some((x) => x.severity === "block"))} />
            {f === "seo_meta" && (() => {
              const n = plain.seo_meta.length;
              const inBand = inMetaBand(n, seo);
              if (!seo || inBand == null) return null;
              return (
                <div style={{ fontSize: TYPE.caption, marginTop: SPACE["2xs"], color: inBand ? K.success : K.danger, fontFamily: mono }}>
                  {tm("metaBand", n, seo.meta.min, seo.meta.max)}
                </div>
              );
            })()}
          </div>
        ))}
        {LIST_FIELDS.map((f) => (
          <div key={f}>
            <FieldLabel field={f} findings={byField(f)} />
            <Textarea value={plain[f]} readOnly={readOnly} onChange={(e) => setField(f, e.target.value)} rows={5}
              placeholder={tm("onePerLine")} style={{ ...boxStyle(false), fontFamily: mono, fontSize: TYPE.caption }} />
            <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"] }}>{tm("onePerLine")}</div>
          </div>
        ))}
      </div>

      {!readOnly && mayPublish && (
        <div style={{ marginTop: space(5), paddingTop: SPACE.md, borderTop: `1px solid ${K.line}` }}>
          {ws.human_attest_publish && codes.length > 0 && (
            <fieldset style={{ border: "none", margin: `0 0 ${SPACE.md}`, padding: 0, display: "grid", gap: SPACE.xs }}>
              <legend style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.ink, marginBottom: SPACE.xs }}>
                {t("confirmTitle")}
              </legend>
              {codes.map((c) => (
                <Checkbox
                  key={c}
                  checked={ticked.has(c)}
                  onChange={(e) => setTicked((s) => {
                    const next = new Set(s);
                    if (e.target.checked) next.add(c);
                    else next.delete(c);
                    return next;
                  })}
                  label={c in CONFIRM_KEYS ? t(CONFIRM_KEYS[c as keyof typeof CONFIRM_KEYS]) : c}
                />
              ))}
            </fieldset>
          )}
          <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap" }}>
            {!ws.human_attest_publish && (
              <Button variant="ghost" size="sm" disabled={busy !== null || !ws.draft || dirty} onClick={runChecks}>
                {busy === "checks" ? <Spinner size={12} color="currentColor" /> : <ShieldCheck size={12} />}
                {busy === "checks" ? t("checksRunning") : t("runChecks")}
              </Button>
            )}
            <Button variant="primary" size="sm" disabled={busy !== null || !publishReady} onClick={publish}>
              {busy === "publish" ? <Spinner size={12} color="currentColor" /> : <Send size={12} />}
              {busy === "publish" ? t("publishing") : ws.human_attest_publish ? t("publish") : t("publishChecked")}
            </Button>
            <span style={{ fontSize: TYPE.caption, color: K.muted }}>
              {dirty ? t("saveFirst") : hasBlock ? t("fixFirst") : ws.human_attest_publish ? t("publishHelp") : t("attestOff")}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
