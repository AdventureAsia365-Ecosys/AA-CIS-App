"use client";
// app/admin/ai-gateway/StageRouteEditor.tsx
// AA-686 — per-stage editor for the fallback chain + shadow A/B, inside the Routing tab of AI providers (moved from
// Settings › LLM Models by AA-804 UI part 2, rebuilt on kit controls). The primary model is still set by the
// RoutingTab ModelRow (PATCH /llm-config/{stage});
// this component owns the route: the ordered fallbacks and the optional shadow model
// (PATCH /llm-config/{stage}/route). A shadow doubles the judge cost, so the tech lead wants the ON/OFF
// switch + sample % directly controllable here, with the current state readable at a glance.
// AA-994: text in the UI language (models.messages.ts).
// Route governance (S263, ADR 0009 decision 12): a new fallback chain of a writer / judge stage asks for the eval run
// that backs it, or a break-glass reason (ChangeEvidenceFields in the confirm dialog). A shadow-only change does not
// (the shadow never serves a reply). `warnings` of the save (the failure-domain rule, report only) show as a toast.

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Plus, X } from "lucide-react";
import {
  K, Badge, Button, ChipButton, ConfirmModal, IconButton, Input, Select, Switch, alpha, apiSend, mono, useT, useToast, SPACE, TYPE,
} from "../../_kit";
import { MODELS } from "./models.messages";
import {
  ChangeEvidenceFields, EMPTY_EVIDENCE, evidenceBody, evidenceReady, needsEvidence,
  type ChangeEvidence,
} from "./ChangeEvidenceFields";
import {
  type ModelOption,
  type StageConfigRow,
  modelLabelIn,
  withVia,
} from "./llmShared";
import { useReasonRule } from "../_components/usePageLimits";

const DEFAULT_SAMPLE_PCT = 10;   // technical-constant: what the form starts with; a person sets the saved value
// Same key as RoutingTab LLM_CONFIG_KEY (not imported: RoutingTab imports this file).
const LLM_CONFIG_QUERY = ["llm-config"] as const;
const SAMPLE_QUICK = [0, 10, 20, 50, 100];

interface RoutePatchBody {
  fallback_model_ids?: string[];
  shadow_model_id?: string | null;
  shadow_sample_pct?: number;
  eval_run_id?: string;
  break_glass_reason?: string;
}

/** Options the primary + current fallbacks do not already occupy, available only. */
function addableOptions(row: StageConfigRow, fallbacks: string[]): ModelOption[] {
  const taken = new Set([row.model_id, ...fallbacks]);
  return row.options.filter((o) => o.available && !taken.has(o.model_id));
}

/** Models eligible as a shadow: available, != primary. (Fallbacks may also be a shadow.) */
function shadowOptions(row: StageConfigRow): ModelOption[] {
  return row.options.filter((o) => o.available && o.model_id !== row.model_id);
}

/** `readOnly` (AA-1025 C1 follow-up, a session the API would refuse): every control inside is disabled through the
 *  wrapping fieldset and the Save / Cancel row is hidden; the state line stays readable. */
export function StageRouteEditor({ row, readOnly = false }: { row: StageConfigRow; readOnly?: boolean }) {
  const t = useT(MODELS);
  const rule = useReasonRule("high_impact");
  const toast = useToast();
  const qc = useQueryClient();

  // Local draft of the route; reset on cancel and seeded from the row (the row re-renders with
  // fresh server data after a successful save invalidates the query).
  const [fallbacks, setFallbacks] = useState<string[]>(row.fallback_model_ids ?? []);
  const [shadowOn, setShadowOn] = useState<boolean>(Boolean(row.shadow_model_id));
  const [shadowModel, setShadowModel] = useState<string>(row.shadow_model_id ?? "");
  const [samplePct, setSamplePct] = useState<number>(row.shadow_sample_pct ?? 0);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState("");
  const [evidence, setEvidence] = useState<ChangeEvidence>(EMPTY_EVIDENCE);
  const [evidenceError, setEvidenceError] = useState<string | null>(null);

  const addable = addableOptions(row, fallbacks);
  const shadowOpts = shadowOptions(row);
  const disabledOpts = row.options.filter((o) => !o.available);

  // Dirty = the draft differs from what the server has.
  const origFallbacks = row.fallback_model_ids ?? [];
  const sameFallbacks =
    fallbacks.length === origFallbacks.length && fallbacks.every((m, i) => m === origFallbacks[i]);
  const effShadow = shadowOn ? shadowModel : null;
  const effSample = shadowOn ? samplePct : 0;
  // A new fallback chain of a writer / judge stage needs its evidence (a shadow-only change does not).
  const askEvidence = needsEvidence(row.role, row.stage, row.gated) && !sameFallbacks;
  const dirty =
    !sameFallbacks ||
    effShadow !== (row.shadow_model_id ?? null) ||
    effSample !== (row.shadow_sample_pct ?? 0);

  const mut = useMutation({
    mutationFn: (body: RoutePatchBody) =>
      apiSend<StageConfigRow & { warnings?: string[] }>(`/api/admin/llm-config/${row.stage}/route`, {
        method: "PATCH",
        body,
        admin: true,
      }),
    onSuccess: (data) => {
      const warning = data?.warnings?.[0];
      if (warning) toast.info(t("savedWithWarning", warning));
      else toast.success(t("routeSaved", row.stage));
      setError("");
      setEvidence(EMPTY_EVIDENCE);
      qc.invalidateQueries({ queryKey: LLM_CONFIG_QUERY });
    },
    onError: (e) => {
      // Show the 422 detail inline, don't swallow it.
      setError(e instanceof Error ? e.message : t("saveFailed"));
    },
  });

  function moveFallback(i: number, dir: -1 | 1) {
    const j = i + dir;
    if (j < 0 || j >= fallbacks.length) return;
    const next = [...fallbacks];
    [next[i], next[j]] = [next[j], next[i]];
    setFallbacks(next);
  }
  function removeFallback(id: string) {
    setFallbacks((prev) => prev.filter((m) => m !== id));
  }
  function addFallback(id: string) {
    if (!id) return;
    setFallbacks((prev) => (prev.includes(id) ? prev : [...prev, id]));
  }

  function toggleShadow(on: boolean) {
    setShadowOn(on);
    if (on) {
      // Default to the first eligible shadow model + 10% if none picked yet.
      if (!shadowModel && shadowOpts.length > 0) setShadowModel(shadowOpts[0].model_id);
      if (samplePct === 0) setSamplePct(DEFAULT_SAMPLE_PCT);
    }
  }

  function cancel() {
    setFallbacks(row.fallback_model_ids ?? []);
    setShadowOn(Boolean(row.shadow_model_id));
    setShadowModel(row.shadow_model_id ?? "");
    setSamplePct(row.shadow_sample_pct ?? 0);
    setError("");
    setEvidence(EMPTY_EVIDENCE);
    setEvidenceError(null);
  }

  function confirmSave() {
    if (askEvidence && !evidenceReady(evidence, rule)) {
      setEvidenceError(t("evidenceMissing", rule.range));
      return;
    }
    setConfirming(false);
    setEvidenceError(null);
    // OFF clears the shadow (null) and sample % goes to 0; ON sends the picked model + sample.
    const body: RoutePatchBody = {
      fallback_model_ids: fallbacks,
      shadow_model_id: shadowOn ? shadowModel || null : null,
      shadow_sample_pct: effSample,
      ...(askEvidence ? evidenceBody(evidence) : {}),
    };
    mut.mutate(body);
  }

  const label = (id: string) => modelLabelIn(row.options, id);
  const shadowLabel = effShadow ? label(effShadow) : null;

  return (
    // A fieldset, so `disabled` locks every control inside at once (read-only session); minWidth 0 because a
    // fieldset's default min-width is its min-content.
    <fieldset
      disabled={readOnly}
      data-testid={`llm-route-editor-${row.stage}`}
      style={{
        display: "flex",
        flexDirection: "column",
        gap: SPACE.md,
        padding: `${SPACE.md} ${SPACE.md}`,
        margin: `${SPACE.sm} 0 0`,
        minWidth: 0,
        borderRadius: 10,
        border: `1px solid ${K.line2}`,
        background: alpha(K.accent, 3),
      }}
    >
      {/* At-a-glance state line */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center" }}>
        <span style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.ink2 }}>{t("routeEditor")}</span>
        <span data-testid={`llm-shadow-state-${row.stage}`} style={{ fontSize: TYPE.caption, color: K.muted }}>
          {effShadow ? (
            <>
              {t("shadowLabel")} <b style={{ color: K.ink2 }}>{shadowLabel}</b> · {effSample}%
            </>
          ) : (
            <>{t("shadowLabel")} <b style={{ color: K.ink2 }}>{t("off")}</b></>
          )}
        </span>
        <span data-testid={`llm-scope-${row.stage}`} title={t("scopeHint")} style={{ fontSize: TYPE.caption, color: K.muted }}>
          {t("dataScope")}{" "}
          <b style={{ color: K.ink2 }}>
            {!row.allowed_scopes
              ? t("scopeNotSet")
              : row.allowed_scopes.includes("vendor_direct")
                ? t("scopeVendorDirect")
                : t("scopeAwsOnly")}
          </b>
        </span>
      </div>

      {/* Fallback chain */}
      <div>
        <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: SPACE.xs }}>
          {t("fallbackChain")}
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs, alignItems: "center" }}>
          <span style={{
            display: "inline-flex", alignItems: "center", gap: SPACE.xs, padding: `${SPACE["2xs"]} ${SPACE.sm}`, borderRadius: 999,
            fontSize: TYPE.caption, border: `1px solid ${K.line}`, background: K.line2, color: K.ink2,
          }}>
            <b>{label(row.model_id)}</b>
            <span style={{ color: K.muted2 }}>{t("primary")}</span>
          </span>
          {fallbacks.map((id, i) => (
            <span
              key={id}
              data-testid={`llm-fallback-chip-${row.stage}-${id}`}
              style={{
                display: "inline-flex", alignItems: "center", gap: SPACE.xs, padding: `${SPACE["2xs"]} ${SPACE.xs} ${SPACE["2xs"]} ${SPACE.sm}`,
                borderRadius: 999, fontSize: TYPE.caption, border: `1px solid ${K.line}`, background: K.card, color: K.ink2,
              }}
            >
              <span aria-hidden style={{ color: K.muted2 }}>→</span>
              {label(id)}
              <IconButton variant="plain" size="xs" label={t("moveUp", id)} onClick={() => moveFallback(i, -1)}
                disabled={i === 0 || mut.isPending}>
                <ArrowUp size={12} />
              </IconButton>
              <IconButton variant="plain" size="xs" label={t("moveDown", id)} onClick={() => moveFallback(i, 1)}
                disabled={i === fallbacks.length - 1 || mut.isPending}>
                <ArrowDown size={12} />
              </IconButton>
              <IconButton variant="plain" size="xs" tone="danger" label={t("remove", id)}
                onClick={() => removeFallback(id)} disabled={mut.isPending}>
                <X size={12} />
              </IconButton>
            </span>
          ))}
          {fallbacks.length === 0 && (
            <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>{t("noFallbacks")}</span>
          )}
        </div>
        {(addable.length > 0 || disabledOpts.length > 0) && (
          <div style={{ display: "flex", alignItems: "center", gap: SPACE.xs, marginTop: SPACE.sm }}>
            <Plus size={12} style={{ color: K.muted2 }} />
            <Select
              size="sm"
              data-testid={`llm-fallback-add-${row.stage}`}
              aria-label={t("addFallback")}
              value=""
              disabled={mut.isPending}
              onChange={(e) => addFallback(e.target.value)}
              style={{ flex: "0 1 320px", minWidth: 0 }}
              options={[
                { value: "", label: t("addFallback"), disabled: true },
                ...addable.map((o) => ({ value: o.model_id, label: withVia(o.label, o.via) })),
                ...disabledOpts.map((o) => ({
                  value: o.model_id, disabled: true,
                  label: `${withVia(o.label, o.via)} — ${o.reason ?? t("notAvailableLower")}`,
                })),
              ]}
            />
          </div>
        )}
      </div>

      {/* Shadow A/B */}
      <div>
        <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap", marginBottom: SPACE.xs }}>
          <span style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, textTransform: "uppercase", letterSpacing: "0.06em" }}>
            {t("shadowAb")}
          </span>
          <Switch
            checked={shadowOn}
            onChange={toggleShadow}
            label={t("shadowFor", row.stage)}
            testId={`llm-shadow-switch-${row.stage}`}
            disabled={mut.isPending || shadowOpts.length === 0}
          />
          <span style={{ fontSize: TYPE.caption, fontWeight: 600, color: shadowOn ? K.accentDeep : K.muted }}>
            {shadowOn ? t("on") : t("offUpper")}
          </span>
          <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>
            {t("shadowHint")}
          </span>
        </div>

        {shadowOn && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center" }}>
            <Select
              size="sm"
              data-testid={`llm-shadow-model-${row.stage}`}
              aria-label={t("pickShadow")}
              value={shadowModel}
              disabled={mut.isPending}
              onChange={(e) => setShadowModel(e.target.value)}
              style={{ flex: "0 1 320px", minWidth: 0 }}
              options={[
                { value: "", label: t("pickShadow"), disabled: true },
                ...shadowOpts.map((o) => ({ value: o.model_id, label: withVia(o.label, o.via) })),
              ]}
            />
            <div style={{ display: "flex", alignItems: "center", gap: SPACE.xs }}>
              <label style={{ fontSize: TYPE.caption, color: K.muted }} htmlFor={`sample-${row.stage}`}>{t("samplePct")}</label>
              <Input
                size="sm"
                id={`sample-${row.stage}`}
                data-testid={`llm-shadow-pct-${row.stage}`}
                type="number"
                min={0}
                max={100}
                step={1}
                value={samplePct}
                disabled={mut.isPending}
                onChange={(e) => {
                  // S280: the API takes a whole percentage (shadow_sample_pct: int); 12.5 used to come back as a 422.
                  const v = Number(e.target.value);
                  setSamplePct(Number.isNaN(v) ? 0 : Math.round(Math.max(0, Math.min(100, v))));
                }}
                style={{ width: 76 }}
              />
            </div>
            <div style={{ display: "flex", gap: SPACE.xs }}>
              {SAMPLE_QUICK.map((p) => (
                <ChipButton key={p} size="sm" selected={samplePct === p} onClick={() => setSamplePct(p)}
                  disabled={mut.isPending}>
                  {p}
                </ChipButton>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Footer: save / cancel / error */}
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap" }}>
        {!readOnly && (
          <>
            <Button size="sm" variant="primary" disabled={!dirty || mut.isPending} onClick={() => setConfirming(true)}>
              {mut.isPending ? t("saving") : t("saveRoute")}
            </Button>
            <Button size="sm" variant="ghost" disabled={!dirty || mut.isPending} onClick={cancel}>
              {t("cancel")}
            </Button>
          </>
        )}
        {disabledOpts.length > 0 && (
          <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>
            {t("unavailable", disabledOpts.length)}
          </span>
        )}
        {error && (
          <span data-testid={`llm-route-error-${row.stage}`} style={{ fontSize: TYPE.caption, color: K.danger }}>
            {error}
          </span>
        )}
        <span style={{ marginLeft: "auto" }}>
          <Badge tone="neutral" dot={false}>{row.role}</Badge>
        </span>
      </div>

      <ConfirmModal
        open={confirming}
        onClose={() => { setConfirming(false); setEvidenceError(null); }}
        onConfirm={confirmSave}
        title={t("changeRouteTitle", row.stage)}
        confirmLabel={t("confirmChange")}
        body={
          <div style={{ fontSize: TYPE.small, color: K.body }}>
            <p style={{ marginTop: 0 }}>
              {t("changeRouteA")} <b style={{ fontFamily: mono }}>{row.stage}</b> {t("changeRouteB")}
            </p>
            <div style={{ fontSize: TYPE.small, color: K.ink2 }}>
              <div>{t("fallbacksLine", fallbacks.length ? fallbacks.map(label).join(" → ") : t("nonePrimaryOnly"))}</div>
              <div style={{ marginTop: SPACE.xs }}>
                {t("shadowLabel")} {effShadow ? <>{shadowLabel} · {effSample}%</> : t("off")}
                {effShadow && (
                  <span style={{ color: K.amber }}>{t("secondCall", effSample)}</span>
                )}
              </div>
            </div>
            {askEvidence && (
              <ChangeEvidenceFields stage={row.stage} value={evidence} error={evidenceError}
                onChange={(next) => { setEvidence(next); setEvidenceError(null); }} />
            )}
          </div>
        }
      />
    </fieldset>
  );
}

