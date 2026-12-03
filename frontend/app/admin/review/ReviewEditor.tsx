"use client";
// app/admin/review/ReviewEditor.tsx
// AA-662 PR 2 — the expanded field editor for one review-queue row. Logic (edit → PATCH → reset
// revalidate → re-validate job → poll → read verdict) is unchanged from the original page.tsx;
// it now calls reviewApi and reports via the kit toast instead of inline state where useful.

import { AlertTriangle, Edit3, Save, ShieldCheck, XCircle } from "lucide-react";
import { useState } from "react";
import { K, mono, sans, AiNotice, Button, useFormat, useT, Input, Textarea, Spinner, KX, SPACE, TYPE, space } from "../../_kit";
import { FIELD, M } from "./messages";
import { ClaimChecks } from "./ClaimChecks";
import { inMetaBand } from "@/lib/qualityThresholds";
import { useSeoBands } from "../_components/useQualityThresholds";
import {
  AREA_FIELDS,
  LIST_FIELDS,
  TEXT_FIELDS,
  draftToPatchValue,
  failureMap,
  toDraft,
  type ReviewItem,
} from "./reviewModel";
import {
  fetchRevalidateState,
  patchGenerated,
  pollJob,
  startRevalidate,
} from "./reviewApi";

function RevalidatePill({ state }: { state: boolean | null }) {
  const t = useT(M);
  const cfg =
    state === true
      ? { bg: K.successSoft, color: K.success, label: t("revalPassed"), Icon: ShieldCheck }
      : state === false
        ? { bg: K.dangerSoft, color: K.danger, label: t("revalFailed"), Icon: XCircle }
        : { bg: K.amberSoft, color: KX.amberDeep, label: t("needsReval"), Icon: AlertTriangle };
  const { Icon } = cfg;
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: SPACE.xs,
        fontSize: TYPE.caption,
        fontWeight: 600,
        padding: `${SPACE["2xs"]} ${SPACE.sm}`,
        borderRadius: 20,
        background: cfg.bg,
        color: cfg.color,
      }}
    >
      <Icon size={11} /> {cfg.label}
    </span>
  );
}

function FieldLabel({ field, fails }: { field: string; fails?: { code: string; reason: string }[] }) {
  const failed = !!fails?.length;
  const fieldName = useT(FIELD);
  return (
    <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, marginBottom: SPACE.xs, flexWrap: "wrap" }}>
      <span
        style={{
          fontSize: TYPE.caption,
          fontWeight: 700,
          textTransform: "uppercase",
          letterSpacing: "0.1em",
          color: failed ? K.danger : K.neutralFg,
        }}
      >
        {field in FIELD.en ? fieldName(field as keyof typeof FIELD.en) : field}
      </span>
      {failed &&
        fails!.map((f, i) => (
          <span
            key={i}
            title={f.code}
            style={{
              fontSize: TYPE.caption,
              color: K.danger,
              background: K.dangerSoft,
              border: `1px solid ${K.dangerBorder}`,
              borderRadius: 4,
              padding: `${SPACE["2xs"]} ${SPACE.xs}`,
            }}
          >
            {f.reason}
          </span>
        ))}
    </div>
  );
}

function fieldBoxStyle(failed: boolean): React.CSSProperties {
  return {
    width: "100%",
    boxSizing: "border-box",
    fontFamily: sans,
    fontSize: TYPE.small,
    color: K.body,
    padding: `${SPACE.sm} ${SPACE.sm}`,
    borderRadius: 6,
    background: K.card,
    lineHeight: 1.6,
    border: `1px solid ${failed ? K.dangerBorder : K.line}`,
    outline: "none",
    resize: "vertical",
  };
}

function ItineraryPreview({ text }: { text: string }) {
  const lines = (text || "").split("\n");
  return (
    <div
      style={{
        fontFamily: sans,
        fontSize: TYPE.caption,
        color: K.body,
        lineHeight: 1.7,
        padding: `${SPACE.sm} ${SPACE.sm}`,
        borderRadius: 6,
        background: K.bg,
        border: `1px solid ${K.line}`,
        maxHeight: 320,
        overflowY: "auto",
        whiteSpace: "pre-wrap",
      }}
    >
      {lines.map((ln, i) =>
        /^\s*Day\s+\d+/i.test(ln) ? (
          <div key={i} style={{ fontWeight: 700, color: K.ink, marginTop: i ? SPACE.sm : 0 }}>
            {ln}
          </div>
        ) : (
          <div key={i}>{ln || "\u00A0"}</div>
        ),
      )}
    </div>
  );
}

export function ReviewEditor({
  item,
  onSaved,
  onRevalidated,
  readOnly = false,
  canLabel = false,
}: {
  item: ReviewItem;
  onSaved: (id: string) => void;
  onRevalidated: (id: string, passed: boolean | null) => void;
  /** AA-878 — the read-only viewer: no Save / Re-validate (the BFF and the backend refuse them anyway). */
  readOnly?: boolean;
  /** AA-845 — may mark sentences unsupported in the Source check (review.act). */
  canLabel?: boolean;
}) {
  const seo = useSeoBands();
  const t = useT(M);
  const { formatDateTime } = useFormat();
  const [draft, setDraft] = useState<Record<string, string>>(() => toDraft(item.raw));
  const [dirty, setDirty] = useState<Set<string>>(new Set());
  const [saving, setSaving] = useState(false);
  const [revalidating, setRevalidating] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const fails = failureMap(item.raw.failures);

  // Note: this editor is mounted with a `key={item.id}` by the parent drawer, so switching rows
  // remounts it with a fresh draft from the lazy initial state above — no reset-in-effect needed
  // (the React Compiler forbids setState in an effect; AGENTS.md).

  function set(field: string, value: string) {
    setDraft((d) => ({ ...d, [field]: value }));
    setDirty((s) => new Set(s).add(field));
    setMsg(null);
  }

  async function save() {
    if (dirty.size === 0) {
      setMsg({ kind: "err", text: t("noChanges") });
      return;
    }
    setSaving(true);
    setMsg(null);
    const body: Record<string, unknown> = {};
    for (const f of dirty) body[f] = draftToPatchValue(f, draft[f]);
    try {
      await patchGenerated(item.raw.tour_id, item.raw.generated_content_id, body);
      setDirty(new Set());
      onSaved(item.id);
      setMsg({ kind: "ok", text: t("savedReval") });
    } catch (err) {
      setMsg({ kind: "err", text: err instanceof Error ? err.message : t("saveFailed") });
    } finally {
      setSaving(false);
    }
  }

  async function revalidate() {
    if (dirty.size > 0) {
      setMsg({ kind: "err", text: t("saveFirst") });
      return;
    }
    setRevalidating(true);
    setMsg(null);
    try {
      const { job_id } = await startRevalidate(
        item.raw.tour_id, item.raw.generated_content_id, (s) => t("revalStartFailed", s),
      );
      const outcome = await pollJob(job_id);
      if (outcome === "succeeded") {
        const passed = await fetchRevalidateState(item.id);
        onRevalidated(item.id, passed);
        setMsg(
          passed === true
            ? { kind: "ok", text: t("revalOk") }
            : { kind: "err", text: t("revalFix") },
        );
      } else {
        onRevalidated(item.id, null);
        setMsg({
          kind: "err",
          text:
            outcome === "timeout"
              ? t("revalSlow")
              : outcome === "interrupted"
                ? t("revalInterrupted")
                : t("revalJobFailed"),
        });
      }
    } catch (err) {
      setMsg({ kind: "err", text: err instanceof Error ? err.message : t("revalError") });
    } finally {
      setRevalidating(false);
    }
  }

  return (
    <div style={{ borderTop: `1px solid ${K.line}`, padding: `${SPACE.lg} ${space(5)}`, background: K.bg }}>
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, marginBottom: SPACE.lg, flexWrap: "wrap" }}>
        <RevalidatePill state={item.revalidate_passed} />
        {item.human_edited && (
          <span style={{ fontSize: TYPE.caption, color: K.muted, display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
            <Edit3 size={11} /> {t("editedLabel")}
            {item.edited_at ? ` · ${formatDateTime(item.edited_at)}` : ""}
            {item.reviewed_by ? ` · ${item.reviewed_by}` : ""}
          </span>
        )}
        <div style={{ flex: 1 }} />
        {readOnly ? (
          <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("viewOnly")}</span>
        ) : (
          <>
            <Button variant="ghost" size="sm" disabled={saving || dirty.size === 0} onClick={save}>
              {saving ? <Spinner size={12} color="currentColor" /> : <Save size={12} />} {t("saveEdits")}
              {dirty.size ? ` (${dirty.size})` : ""}
            </Button>
            <Button variant="primary" size="sm" disabled={revalidating || dirty.size > 0} onClick={revalidate}>
              {revalidating ? <Spinner size={12} color="currentColor" /> : <ShieldCheck size={12} />} {t("revalidate")}
            </Button>
          </>
        )}
      </div>

      {msg && (
        <div
          style={{
            fontSize: TYPE.caption,
            padding: `${SPACE.sm} ${SPACE.md}`,
            borderRadius: 6,
            marginBottom: SPACE.md,
            background: msg.kind === "ok" ? K.successSoft : K.dangerSoft,
            color: msg.kind === "ok" ? K.success : K.danger,
          }}
        >
          {msg.text}
        </div>
      )}

      {/* AA-1033: the reviewer edits AI-written text here; the kit staff notice sits above it. */}
      <AiNotice style={{ marginBottom: SPACE.md }} />

      <ClaimChecks reviewId={item.id} canLabel={canLabel} />

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 260px), 1fr))", gap: `${SPACE.md} ${space(5)}` }}>
        {TEXT_FIELDS.map((f) => (
          <div key={f} style={{ gridColumn: f === "seo_title" ? "1 / -1" : "auto" }}>
            <FieldLabel field={f} fails={fails[f]} />
            <Input value={draft[f]} readOnly={readOnly} onChange={(e) => set(f, e.target.value)} style={fieldBoxStyle(!!fails[f])} />
          </div>
        ))}

        {AREA_FIELDS.map((f) => (
          <div key={f} style={{ gridColumn: "1 / -1" }}>
            <FieldLabel field={f} fails={fails[f]} />
            <Textarea
              value={draft[f]}
              readOnly={readOnly}
              onChange={(e) => set(f, e.target.value)}
              rows={f === "aa_summary" || f === "aa_description" ? 4 : 2}
              style={fieldBoxStyle(!!fails[f])}
            />
            {f === "seo_meta" &&
              (() => {
                const n = draft.seo_meta.length;
                const inBand = inMetaBand(n, seo);
                if (!seo || inBand == null) return null;   // the band in force has not loaded yet
                return (
                  <div style={{ fontSize: TYPE.caption, marginTop: SPACE["2xs"], color: inBand ? K.success : K.danger, fontFamily: mono }}>
                    {t("metaBand", n, seo.meta.min, seo.meta.max)}
                  </div>
                );
              })()}
          </div>
        ))}

        {LIST_FIELDS.map((f) => (
          <div key={f}>
            <FieldLabel field={f} fails={fails[f]} />
            <Textarea
              value={draft[f]}
              readOnly={readOnly}
              onChange={(e) => set(f, e.target.value)}
              rows={5}
              placeholder={t("onePerLine")}
              style={{ ...fieldBoxStyle(!!fails[f]), fontFamily: mono, fontSize: TYPE.caption }}
            />
            <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"] }}>{t("onePerLine")}</div>
          </div>
        ))}

        <div style={{ gridColumn: "1 / -1" }}>
          <FieldLabel field="aa_itineraries" fails={fails.aa_itineraries} />
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 260px), 1fr))", gap: SPACE.md }}>
            <Textarea
              value={draft.aa_itineraries}
              readOnly={readOnly}
              onChange={(e) => set("aa_itineraries", e.target.value)}
              rows={14}
              style={{ ...fieldBoxStyle(!!fails.aa_itineraries), fontFamily: mono, fontSize: TYPE.caption }}
            />
            <ItineraryPreview text={draft.aa_itineraries} />
          </div>
        </div>

        <div style={{ gridColumn: "1 / -1" }}>
          <FieldLabel field="og_tags" />
          <pre
            style={{
              margin: 0,
              fontFamily: mono,
              fontSize: TYPE.caption,
              color: K.muted,
              padding: `${SPACE.sm} ${SPACE.sm}`,
              borderRadius: 6,
              background: K.bg,
              border: `1px solid ${K.line}`,
              overflowX: "auto",
            }}
          >
            {JSON.stringify(item.raw.og_tags ?? {}, null, 2)}
          </pre>
          <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"] }}>
            {t("ogReadOnly")}
          </div>
        </div>
      </div>
    </div>
  );
}
