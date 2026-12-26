"use client";
// app/admin/tenants/_components/Tenant360Brand.tsx
// AA-1308: the Brand & voice section of Tenant 360, moved from TenantDetail.tsx (same fields, same order, same write).
// AA-557 J.24: an admin reads and overwrites the exact shared.tenant_brand_rules row the tenant's own Brand page
// reads and writes, through the admin-scoped PUT /admin/tenants/{id}/brand-identity (api/routers/admin.py says why the
// tenant-facing endpoint could not be reused).

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Button, Field, Input, K, SPACE, Spinner, TYPE, Textarea, mono, space, useFormat, useT } from "../../../_kit";
import { TEN } from "../messages";
import { PanelError, PanelLoading } from "./PanelState";
import { Tenant360VoiceSections } from "./Tenant360VoiceSummary";
import { tenantDetailsKey, useTenantDetails, type TenantDetails } from "./useTenantDetails";

type Rules = TenantDetails["brand_rules"];
type Tr = ReturnType<typeof useT<typeof TEN.en>>;

// ── Read ──────────────────────────────────────────────────────────────────────

/** The system prompt is long: the read view shows its start, Edit shows all of it. */
const PROMPT_PREVIEW = 400;   // technical-constant: a text preview, not a limit

function Block({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <div style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em", color: K.muted, marginBottom: SPACE.xs }}>{label}</div>
      {children}
    </div>
  );
}

function Chips({ items, background, color }: { items: string[]; background: string; color: string }) {
  return (
    <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap" }}>
      {items.map((x, i) => (
        <span key={i} style={{ fontSize: TYPE.caption, padding: `${SPACE["2xs"]} ${SPACE.sm}`, background, color, borderRadius: 20 }}>{x}</span>
      ))}
    </div>
  );
}

const boxStyle: React.CSSProperties = {
  padding: `${SPACE.sm} ${SPACE.md}`, background: K.card, border: `1px solid ${K.line}`, borderRadius: 8,
  fontSize: TYPE.caption, color: K.body, lineHeight: 1.6, whiteSpace: "pre-wrap", overflowWrap: "anywhere",
};

/** The filled fields, in reading order; an empty one is left out. */
function brandBlocks(rules: Rules, t: Tr): { label: string; body: React.ReactNode }[] {
  const text = (v: string) => v && <div style={{ fontSize: TYPE.small, color: K.body }}>{v}</div>;
  const box = (v: string | null, font?: string) => v && <div style={{ ...boxStyle, fontFamily: font }}>{v}</div>;
  const chips = (v: string[], bg: string, fg: string) => v.length > 0 && <Chips items={v} background={bg} color={fg} />;
  const prompt = rules.system_prompt ?? "";
  return [
    { label: t("brandName"), body: text(rules.brand_name) },
    { label: t("brandType"), body: text(rules.brand_type) },
    { label: t("coreIdea"), body: text(rules.core_idea) },
    { label: t("targetMarkets"), body: chips(rules.target_markets, K.line2, K.body) },
    { label: t("customerSegment"), body: text(rules.customer_segment) },
    { label: t("customerMindset"), body: text(rules.customer_mindset) },
    { label: t("toneOfVoice"), body: chips(rules.voice_examples, K.accentTint, K.accentDeep) },
    { label: t("writingStyle"), body: box(rules.style_guide) },
    { label: t("goodExamples"), body: box(rules.good_examples) },
    { label: t("defaultCta"), body: text(rules.default_cta ?? "") },
    { label: t("systemPrompt"), body: box(prompt.length > PROMPT_PREVIEW ? `${prompt.slice(0, PROMPT_PREVIEW)}…` : prompt, mono) },
    { label: t("forbiddenWords", rules.forbidden_words.length), body: chips(rules.forbidden_words, K.dangerSoft, K.danger) },
  ].filter((x) => !!x.body);
}

function BrandView({ rules, saved, reading, onEdit }: { rules: Rules; saved: boolean; reading: boolean; onEdit: () => void }) {
  const t = useT(TEN);
  const { formatDate } = useFormat();
  const blocks = brandBlocks(rules, t);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <div style={{ display: "flex", gap: SPACE.lg, fontSize: TYPE.caption, color: K.muted2 }}>
          <span>{t("versions", rules.version_count)}</span>
          {rules.last_updated && <span>{t("lastUpdated", formatDate(rules.last_updated))}</span>}
        </div>
        <Button variant="secondary" size="sm" disabled={reading} onClick={onEdit}>{t("edit")}</Button>
      </div>
      {saved && <span role="status" style={{ fontSize: TYPE.caption, color: K.success }}>{t("saved")}</span>}
      {blocks.length === 0
        ? <div style={{ padding: `${space(5)} 0`, textAlign: "center", fontSize: TYPE.caption, color: K.muted }}>{t("noBrand")}</div>
        : blocks.map((b) => <Block key={b.label} label={b.label}>{b.body}</Block>)}
    </div>
  );
}

// ── Edit ──────────────────────────────────────────────────────────────────────

const formOf = (r: Rules) => ({
  brand_name: r.brand_name, brand_type: r.brand_type, core_idea: r.core_idea,
  target_markets: r.target_markets.join(", "),
  customer_segment: r.customer_segment, customer_mindset: r.customer_mindset,
  tone_of_voice: r.voice_examples.join(", "),
  style_guide: r.style_guide ?? "", good_examples: r.good_examples, default_cta: r.default_cta ?? "",
  system_prompt: r.system_prompt ?? "", forbidden_words: r.forbidden_words.join(", "),
});
type BrandForm = ReturnType<typeof formOf>;

/** The form's fields in order; `rows` = a text area. */
const FIELDS: readonly { key: keyof BrandForm; label: (t: Tr) => string; rows?: number }[] = [
  { key: "brand_name", label: (t) => t("brandName") },
  { key: "brand_type", label: (t) => t("brandType") },
  { key: "core_idea", label: (t) => t("coreIdea"), rows: 2 },
  { key: "target_markets", label: (t) => t("targetMarketsCsv") },
  { key: "customer_segment", label: (t) => t("customerSegment"), rows: 2 },
  { key: "customer_mindset", label: (t) => t("customerMindset"), rows: 2 },
  { key: "tone_of_voice", label: (t) => t("toneCsv") },
  { key: "style_guide", label: (t) => t("writingStyle"), rows: 4 },
  { key: "good_examples", label: (t) => t("goodExamples"), rows: 3 },
  { key: "default_cta", label: (t) => t("defaultCta") },
  { key: "system_prompt", label: (t) => t("systemPrompt"), rows: 5 },
  { key: "forbidden_words", label: (t) => t("forbiddenCsv") },
];

const words = (csv: string) => csv.split(",").map((w) => w.trim()).filter(Boolean);

function BrandEdit({ rules, tenantId, onCancel, onSaved }: {
  rules: Rules; tenantId: string; onCancel: () => void; onSaved: () => Promise<void>;
}) {
  const t = useT(TEN);
  const [form, setForm] = useState<BrandForm>(() => formOf(rules));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    setSaving(true); setError("");
    try {
      const res = await fetch(`/api/admin/tenants/${tenantId}/brand-identity`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...form,
          forbidden_words: words(form.forbidden_words), target_markets: words(form.target_markets),
          tone_of_voice: words(form.tone_of_voice),
        }),
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        setError(typeof d.detail === "string" ? d.detail : t("saveFailed"));
        return;
      }
      await onSaved();
    } catch { setError(t("connectionError")); } finally { setSaving(false); }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md, maxWidth: 560 }}>
      {FIELDS.map((f) => {
        const props = { value: form[f.key], onChange: (e: { target: { value: string } }) => setForm((x) => ({ ...x, [f.key]: e.target.value })) };
        return (
          <Field key={f.key} label={f.label(t)}>
            {f.rows ? <Textarea rows={f.rows} {...props} /> : <Input {...props} />}
          </Field>
        );
      })}
      {error && (
        <div role="alert" style={{ padding: `${SPACE.sm} ${SPACE.md}`, background: K.dangerSoft, border: `1px solid ${K.dangerBorder}`, borderRadius: 8, fontSize: TYPE.caption, color: K.danger }}>{error}</div>
      )}
      <div style={{ display: "flex", gap: SPACE.sm }}>
        <Button variant="primary" size="sm" disabled={saving} onClick={save}>
          {saving ? <><Spinner size={12} /> {t("saving")}</> : t("save")}
        </Button>
        <Button variant="secondary" size="sm" disabled={saving} onClick={onCancel}>{t("cancel")}</Button>
      </div>
    </div>
  );
}

// ── The section ───────────────────────────────────────────────────────────────

/** The form takes its values once and a save writes every field, so it must open on the rules in force: a save stays in
 *  "Saving" until they are read again, and Edit waits while they are being read (`reading`). */
function BrandRules({ rules, tenantId, reading }: { rules: Rules; tenantId: string; reading: boolean }) {
  const qc = useQueryClient();
  const [mode, setMode] = useState<"view" | "edit" | "saved">("view");
  if (mode === "edit") {
    return (
      <BrandEdit rules={rules} tenantId={tenantId} onCancel={() => setMode("view")}
        onSaved={async () => { await qc.invalidateQueries({ queryKey: tenantDetailsKey(tenantId) }); setMode("saved"); }} />
    );
  }
  return <BrandView rules={rules} saved={mode === "saved"} reading={reading} onEdit={() => setMode("edit")} />;
}

/** AA-921 (S300, tech lead S265): the learned voice sits with the brand it serves: the voice summary per writer, then
 *  the Voice memory card, for roles that read the tenant (`voice`). */
export function TenantBrand({ tenantId, voice }: { tenantId: string; voice: boolean }) {
  const t = useT(TEN);
  const q = useTenantDetails(tenantId);
  return (
    <>
      {q.isPending ? <PanelLoading label={t("loading")} cols={2} />
        : q.isError ? <PanelError message={t("detailsLoadError")} onRetry={() => q.refetch()} />
          : <BrandRules rules={q.data.brand_rules} tenantId={tenantId} reading={q.isFetching} />}
      {voice && <Tenant360VoiceSections tenantId={tenantId} />}
    </>
  );
}
