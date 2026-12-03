"use client";
// app/admin/_components/BrandIdentityEditor.tsx — Brand Identity v3 (AA-129)
// AA-663 — moved from the top-level /admin/brand page into Settings → "Brand Identity" (the old
// URL redirects there, next.config.ts). Rendered inside the Settings page, so no sidebar/header.
// GET  /api/admin/brands         → list brands
// GET  /api/admin/brands/{name}  → brand detail + history (with full version data)
// POST /api/admin/brands         → create brand
// PUT  /api/admin/brands/{name}  → update brand (new version)
// POST /api/admin/brands/{name}/activate → {version: N} → set version as active
// DELETE /api/admin/brands/{name} → soft delete

import { useState, useEffect, useCallback, useRef } from "react";
import { Plus, Trash2, ChevronDown, ChevronUp, RefreshCw, Upload, X } from "lucide-react";
import { can } from "@/lib/rbac";
import { M } from "./BrandIdentityEditor.messages";
import {
  Badge, Button, IconButton, K, KX, LinkButton, Pressable, Section, alpha, sans, serif, Input, Textarea, useConfirm,
  useAdminIdentity, useT, SPACE, TYPE, space, FRAME_PADDING,
} from "../../_kit";

// ─── Types ────────────────────────────────────────────────────────────────────

interface BrandSummary {
  brand_name: string;
  brand_type: string | null;
  core_idea: string | null;
  version: number;
  is_active: boolean;
  updated_at: string | null;
}

interface VersionHistoryEntry {
  version: number;
  is_active: boolean;
  updated_at: string | null;
  brand_type: string;
  core_idea: string;
  customer_segment: string;
  customer_mindset: string;
  tone_of_voice: string[];
  writing_style: string;
  should_write: string;
  forbidden_words: string[];
  target_markets: string[];
  rewrite_language: string;
}

interface BrandDetail {
  brand_name: string;
  brand_type: string;
  core_idea: string;
  customer_segment: string;
  customer_mindset: string;
  tone_of_voice: string[];
  writing_style: string;
  good_examples: string;
  should_write: string;
  forbidden_words: string[];
  target_markets: string[];
  rewrite_language: string;
  version: number;
  is_active: boolean;
  updated_at: string | null;
  history: VersionHistoryEntry[];
}

// ─── Tags input ───────────────────────────────────────────────────────────────

function TagsInput({ value, onChange, placeholder, readOnly }: {
  value: string[];
  onChange: (v: string[]) => void;
  placeholder?: string;
  readOnly?: boolean;
}) {
  const t = useT(M);
  const [input, setInput] = useState("");
  function add() {
    const trimmed = input.trim();
    if (trimmed && !value.includes(trimmed)) onChange([...value, trimmed]);
    setInput("");
  }
  return (
    <div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs, marginBottom: SPACE.xs }}>
        {value.map(tag => (
          <span key={tag} style={{
            display: "inline-flex", alignItems: "center", gap: SPACE.xs,
            padding: `${SPACE["2xs"]} ${SPACE.sm}`, borderRadius: 20, fontSize: TYPE.caption,
            background: K.accentTint, color: K.accentDeep, fontWeight: 600,
          }}>
            {tag}
            {!readOnly && (
              <IconButton variant="plain" size="xs" onClick={() => onChange(value.filter(x => x !== tag))}
                label={t("remove", tag)} style={{ color: K.accentDeep, width: 16, height: 16 }}>
                <X size={11} />
              </IconButton>
            )}
          </span>
        ))}
      </div>
      {!readOnly && (
        <div style={{ display: "flex", gap: SPACE.xs }}>
          <Input
            value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); } }}
            placeholder={placeholder || t("typeAndEnter")}
            style={{
              flex: 1, padding: `${SPACE.sm} ${SPACE.sm}`, border: `1px solid ${K.line}`,
              borderRadius: 6, fontSize: TYPE.small, fontFamily: sans,
              background: K.card, color: K.ink, outline: "none",
            }}
          />
          <Button variant="secondary" onClick={add} style={{ padding: `${SPACE.sm} ${SPACE.md}` }}>{t("add")}</Button>
        </div>
      )}
    </div>
  );
}

// ─── Field helpers ────────────────────────────────────────────────────────────

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ marginBottom: SPACE.lg }}>
      <label style={{ display: "block", fontSize: TYPE.caption, fontWeight: 600, color: K.muted, textTransform: "uppercase", letterSpacing: "0.08em", marginBottom: SPACE.xs }}>
        {label}
      </label>
      {children}
    </div>
  );
}

const inputStyle: React.CSSProperties = {
  width: "100%", padding: `${SPACE.sm} ${SPACE.md}`, border: `1px solid ${K.line}`,
  borderRadius: 6, fontSize: TYPE.small, fontFamily: sans,
  background: K.card, color: K.ink, outline: "none", boxSizing: "border-box",
};

const textareaStyle: React.CSSProperties = {
  ...inputStyle, resize: "vertical" as const,
};

// ─── Brand form state ─────────────────────────────────────────────────────────

interface BrandForm {
  brand_name: string;
  brand_type: string;
  core_idea: string;
  target_markets: string[];
  customer_segment: string;
  customer_mindset: string;
  tone_of_voice: string[];
  writing_style: string;
  good_examples: string;
  should_write: string;
  forbidden_words: string[];
  rewrite_language: string;
}

function emptyForm(): BrandForm {
  return {
    brand_name: "", brand_type: "", core_idea: "",
    target_markets: [], customer_segment: "", customer_mindset: "",
    tone_of_voice: [], writing_style: "", good_examples: "",
    should_write: "", forbidden_words: [], rewrite_language: "en",
  };
}

function detailToForm(d: BrandDetail): BrandForm {
  return {
    brand_name: d.brand_name,
    brand_type: d.brand_type || "",
    core_idea: d.core_idea || "",
    target_markets: d.target_markets || [],
    customer_segment: d.customer_segment || "",
    customer_mindset: d.customer_mindset || "",
    tone_of_voice: d.tone_of_voice || [],
    writing_style: d.writing_style || "",
    good_examples: d.good_examples || "",
    should_write: d.should_write || "",
    forbidden_words: d.forbidden_words || [],
    rewrite_language: d.rewrite_language || "en",
  };
}

function versionToForm(brand_name: string, v: VersionHistoryEntry): BrandForm {
  return {
    brand_name,
    brand_type: v.brand_type || "",
    core_idea: v.core_idea || "",
    target_markets: v.target_markets || [],
    customer_segment: v.customer_segment || "",
    customer_mindset: v.customer_mindset || "",
    tone_of_voice: v.tone_of_voice || [],
    writing_style: v.writing_style || "",
    good_examples: "",
    should_write: v.should_write || "",
    forbidden_words: v.forbidden_words || [],
    rewrite_language: v.rewrite_language || "en",
  };
}

// ─── DOCX parser — HTML mode ──────────────────────────────────────────────────

const KNOWN_HEADINGS = [
  "Brand Identity", "Target Market", "Target Markets",
  "Tone of Voice", "Writing Style",
  "Good Example", "Good Examples",
  "Should Write", "Should Not Write",
];

function isHeading(p: string) {
  return KNOWN_HEADINGS.some(h => p.toLowerCase() === h.toLowerCase());
}

function getInlineLabel(p: string): { key: string; value: string } | null {
  const LABELED_KEYS = ["Brand type", "Core idea", "Primary markets", "Customer segment", "Customer mindset"];
  for (const k of LABELED_KEYS) {
    if (p.toLowerCase().startsWith(k.toLowerCase() + ":")) {
      const colon = p.indexOf(":");
      return { key: k.toLowerCase(), value: p.slice(colon + 1).trim() };
    }
  }
  return null;
}

// Convert mammoth HTML to a flat array of clean paragraph strings.
// Normalises <br> → paragraph boundaries and <li> → paragraphs so that
// traits / rules spread across <br>-joined lines become separate entries.
function htmlToParagraphs(html: string): string[] {
  const normalised = html
    .replace(/<br\s*\/?>/gi, "</p><p>")
    .replace(/<\/li>/gi, "</p>")
    .replace(/<li[^>]*>/gi, "<p>");
  const parser = new DOMParser();
  const doc = parser.parseFromString(normalised, "text/html");
  return Array.from(doc.querySelectorAll("p, h1, h2, h3, h4, h5, h6"))
    .map(el => el.textContent?.trim() || "")
    .filter(Boolean);
}

function parseBrandText(paragraphs: string[]): Partial<BrandForm> {
  const result: Partial<BrandForm> = {};

  // Brand name: first non-empty paragraph that is NOT a known heading, NOT a cis_ key, has no ":"
  for (const p of paragraphs) {
    if (!p || /^cis_[A-Za-z0-9]/.test(p) || isHeading(p) || p.includes(":")) continue;
    result.brand_name = p;
    break;
  }

  // Collect subsequent paragraphs after index startIdx until the next heading or labeled field.
  // Stops at a heading or another inline label — returns collected lines joined by sep.
  function collectAfter(startIdx: number, sep = "\n"): string {
    const parts: string[] = [];
    for (let j = startIdx + 1; j < paragraphs.length; j++) {
      const next = paragraphs[j];
      if (!next) continue;
      if (isHeading(next) || getInlineLabel(next)) break;
      parts.push(next);
    }
    return parts.join(sep);
  }

  let i = 0;
  while (i < paragraphs.length) {
    const p = paragraphs[i];
    if (!p) { i++; continue; }

    const labeled = getInlineLabel(p);
    if (labeled) {
      switch (labeled.key) {
        case "brand type":
          // inline value or next paragraph (when label is a standalone bold heading)
          result.brand_type = labeled.value || collectAfter(i, " ");
          break;

        case "core idea":
          // inline value or next paragraph; do NOT collect multiple (one sentence field)
          result.core_idea = labeled.value || collectAfter(i, " ");
          break;

        case "primary markets": {
          const raw = labeled.value || collectAfter(i, ",");
          if (raw) result.target_markets = raw.split(/[,;]/).map(s => s.trim()).filter(Boolean);
          break;
        }

        case "customer segment": {
          // May have inline start + continuation lines (e.g. "25-40 years old\nSolo travellers...")
          const continuation = collectAfter(i);
          result.customer_segment = [labeled.value, continuation].filter(Boolean).join("\n");
          break;
        }

        case "customer mindset": {
          const continuation = collectAfter(i);
          result.customer_mindset = [labeled.value, continuation].filter(Boolean).join("\n");
          break;
        }
      }
      i++;
      continue;
    }

    // Section headings — collect everything until the next known heading
    if (/^tone of voice$/i.test(p)) {
      const traits: string[] = [];
      for (let j = i + 1; j < paragraphs.length; j++) {
        const next = paragraphs[j];
        if (isHeading(next)) break;
        if (next) traits.push(next);  // each paragraph = one trait
      }
      if (traits.length) result.tone_of_voice = traits;
    }

    if (/^writing style$/i.test(p)) {
      const parts: string[] = [];
      for (let j = i + 1; j < paragraphs.length; j++) {
        const next = paragraphs[j];
        if (isHeading(next)) break;
        if (next) parts.push(next);
      }
      if (parts.length) result.writing_style = parts.join("\n");
    }

    if (/^good examples?$/i.test(p)) {
      const parts: string[] = [];
      for (let j = i + 1; j < paragraphs.length; j++) {
        const next = paragraphs[j];
        if (isHeading(next)) break;
        if (next) parts.push(next);
      }
      if (parts.length) result.good_examples = parts.join("\n");
    }

    if (/^should write$/i.test(p)) {
      const parts: string[] = [];
      for (let j = i + 1; j < paragraphs.length; j++) {
        const next = paragraphs[j];
        if (isHeading(next)) break;
        if (next) parts.push(next);
      }
      if (parts.length) result.should_write = parts.join("\n");
    }

    if (/^should not write$/i.test(p)) {
      const words: string[] = [];
      for (let j = i + 1; j < paragraphs.length; j++) {
        const next = paragraphs[j];
        if (isHeading(next)) break;
        if (next) words.push(next);  // each paragraph = one forbidden rule
      }
      if (words.length) result.forbidden_words = words;
    }

    i++;
  }

  return result;
}

// ─── Main page ────────────────────────────────────────────────────────────────

export default function BrandIdentityEditor() {
  const canEdit = can(useAdminIdentity().role, "content.settings.write");   // AA-882: admin writes, others read only
  const t = useT(M);
  const [brands, setBrands]           = useState<BrandSummary[]>([]);
  const [selected, setSelected]       = useState<string | null>(null);
  const [detail, setDetail]           = useState<BrandDetail | null>(null);
  const [form, setForm]               = useState<BrandForm>(emptyForm());
  const [isNew, setIsNew]             = useState(false);
  const [saving, setSaving]           = useState(false);
  const [msg, setMsg]                 = useState<{ text: string; ok: boolean } | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [loading, setLoading]         = useState(true);
  const [deleting, setDeleting]       = useState(false);
  const { confirm, confirmDialog } = useConfirm();   // AA-1217: the kit ConfirmModal, not the browser's confirm()
  const [parsing, setParsing]         = useState(false);
  const [viewingVersion, setViewingVersion] = useState<number | null>(null);   // null = the active version, N = read-only vN
  const [activating, setActivating]   = useState(false);
  const docxRef                       = useRef<HTMLInputElement>(null);

  const loadBrands = useCallback(async () => {
    setLoading(true);
    try {
      const r = await fetch("/api/admin/brands");
      if (r.ok) setBrands((await r.json()).brands ?? []);
    } finally { setLoading(false); }
  }, []);

  // First load: the state starts as loading, so the effect only sets state once the answer arrives.
  useEffect(() => {
    let alive = true;
    fetch("/api/admin/brands")
      .then(async (r) => { if (alive && r.ok) setBrands((await r.json()).brands ?? []); })
      .catch(() => {})
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, []);

  async function selectBrand(name: string) {
    setSelected(name); setIsNew(false); setMsg(null); setHistoryOpen(false);
    setViewingVersion(null);
    const r = await fetch(`/api/admin/brands/${encodeURIComponent(name)}`);
    if (r.ok) {
      const d: BrandDetail = await r.json();
      setDetail(d);
      setForm(detailToForm(d));
    }
  }

  function startNew() {
    setSelected(null); setDetail(null);
    setForm(emptyForm()); setIsNew(true); setMsg(null);
    setViewingVersion(null);
  }

  function upd<K extends keyof BrandForm>(key: K, val: BrandForm[K]) {
    setForm(f => ({ ...f, [key]: val }));
  }

  function viewVersion(v: VersionHistoryEntry) {
    setViewingVersion(v.version);
    setForm(versionToForm(selected!, v));
    setMsg(null);
  }

  function exitVersionView() {
    setViewingVersion(null);
    if (detail) setForm(detailToForm(detail));
    setMsg(null);
  }

  async function activateVersion(version: number) {
    if (!selected) return;
    if (!(await confirm({ title: t("activateConfirm", version), objectLabel: t("brandObject"), object: selected,
      consequence: t("activateConsequence"), confirmLabel: t("setActiveV", version) }))) return;
    setActivating(true); setMsg(null);
    try {
      const r = await fetch(`/api/admin/brands/${encodeURIComponent(selected)}/activate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version }),
      });
      if (r.ok) {
        await loadBrands();
        await selectBrand(selected);
        setViewingVersion(null);
        setMsg({ text: t("activated", version), ok: true });
      } else {
        const e = await r.json().catch(() => ({}));
        setMsg({ text: e.detail || t("activateFailed"), ok: false });
      }
    } finally { setActivating(false); }
  }

  async function save() {
    setSaving(true); setMsg(null);
    try {
      const payload = { ...form };
      const method  = isNew ? "POST" : "PUT";
      const url     = isNew
        ? "/api/admin/brands"
        : `/api/admin/brands/${encodeURIComponent(selected!)}`;
      const r = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (r.ok) {
        setMsg({ text: isNew ? t("created") : t("updated"), ok: true });
        await loadBrands();
        if (isNew) { setIsNew(false); setSelected(form.brand_name); }
        await selectBrand(isNew ? form.brand_name : selected!);
      } else {
        const e = await r.json().catch(() => ({}));
        setMsg({ text: e.detail || t("saveFailed"), ok: false });
      }
    } finally { setSaving(false); }
  }

  async function deleteBrand() {
    if (!selected) return;
    if (!(await confirm({ title: t("deleteConfirm"), objectLabel: t("brandObject"), object: selected,
      consequence: t("deleteConsequence"), confirmLabel: t("delete"), destructive: true }))) return;
    setDeleting(true); setMsg(null);
    try {
      const r = await fetch(`/api/admin/brands/${encodeURIComponent(selected)}`, { method: "DELETE" });
      if (r.ok) {
        setSelected(null); setDetail(null); setForm(emptyForm());
        setViewingVersion(null);
        await loadBrands();
      } else {
        const e = await r.json().catch(() => ({}));
        setMsg({ text: e.detail || t("deleteFailed"), ok: false });
      }
    } finally { setDeleting(false); }
  }

  async function handleDocx(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setParsing(true); setMsg(null);
    try {
      const arrayBuf = await file.arrayBuffer();
      const mammoth = await import("mammoth");
      const result = await mammoth.convertToHtml({ arrayBuffer: arrayBuf });
      const paragraphs = htmlToParagraphs(result.value);
      const parsed = parseBrandText(paragraphs);
      const fieldCount = Object.keys(parsed).length;
      setForm(f => ({
        ...f,
        ...(parsed.brand_name          ? { brand_name: parsed.brand_name }             : {}),
        ...(parsed.brand_type          ? { brand_type: parsed.brand_type }             : {}),
        ...(parsed.core_idea           ? { core_idea: parsed.core_idea }               : {}),
        ...(parsed.customer_segment    ? { customer_segment: parsed.customer_segment } : {}),
        ...(parsed.customer_mindset    ? { customer_mindset: parsed.customer_mindset } : {}),
        ...(parsed.writing_style       ? { writing_style: parsed.writing_style }       : {}),
        ...(parsed.good_examples       ? { good_examples: parsed.good_examples }       : {}),
        ...(parsed.should_write        ? { should_write: parsed.should_write }         : {}),
        ...(parsed.target_markets?.length  ? { target_markets: parsed.target_markets }   : {}),
        ...(parsed.tone_of_voice?.length   ? { tone_of_voice: parsed.tone_of_voice }     : {}),
        ...(parsed.forbidden_words?.length ? { forbidden_words: parsed.forbidden_words } : {}),
      }));
      setIsNew(true);
      setMsg({ text: t("docxParsed", fieldCount), ok: true });
    } catch {
      setMsg({ text: t("docxFailed"), ok: false });
    } finally {
      setParsing(false);
      if (docxRef.current) docxRef.current.value = "";
    }
  }

  const canSave = isNew ? form.brand_name.trim().length > 0 : selected != null;
  const viewingOld = viewingVersion !== null;
  const isReadOnly = viewingOld || !canEdit;
  const viewedEntry = viewingOld && detail
    ? detail.history.find(h => h.version === viewingVersion) ?? null
    : null;

  return (
        <div style={{ display: "flex", minWidth: 0, minHeight: 640, height: "calc(100vh - 220px)", fontFamily: sans,
                      background: K.bg, border: `1px solid ${K.line}`, borderRadius: 10, overflow: "hidden" }}>{confirmDialog}
          {/* Left panel — brand list */}
          <div style={{ width: 260, borderRight: `1px solid ${K.line}`, background: K.card, display: "flex", flexDirection: "column" }}>
            <div style={{ padding: `${SPACE.lg} ${SPACE.lg} ${SPACE.sm}`, borderBottom: `1px solid ${K.line}`, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, textTransform: "uppercase", letterSpacing: "0.08em" }}>{t("brands")}</span>
              <div style={{ display: "flex", gap: SPACE.xs }}>
                <IconButton variant="plain" size="sm" onClick={loadBrands} label={t("reload")}>
                  <RefreshCw size={13} />
                </IconButton>
                {canEdit && (<>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => { startNew(); docxRef.current?.click(); }}
                  disabled={parsing}
                  title={t("uploadDocx")}
                >
                  <Upload size={11} /> {parsing ? "…" : "DOCX"}
                </Button>
                <input ref={docxRef} type="file" accept=".docx" style={{ display: "none" }} onChange={handleDocx} />
                <Button size="sm" variant="primary" onClick={startNew}>
                  <Plus size={11} /> {t("new")}
                </Button>
                </>)}
              </div>
            </div>

            <div style={{ flex: 1, minHeight: 0, overflowY: "auto" }}>
              {loading ? (
                <div style={{ padding: space(5), fontSize: TYPE.caption, color: K.muted }}>{t("loading")}</div>
              ) : brands.length === 0 ? (
                <div style={{ padding: space(5), fontSize: TYPE.caption, color: K.muted }}>{t("noBrands")}</div>
              ) : brands.map(b => (
                <div
                  key={b.brand_name}
                  onClick={() => selectBrand(b.brand_name)}
                  style={{
                    padding: `${SPACE.md} ${SPACE.lg}`, cursor: "pointer", borderBottom: `1px solid ${K.line}`,
                    background: selected === b.brand_name ? alpha(K.accent, 9) : "transparent",
                    borderLeft: selected === b.brand_name ? `3px solid ${K.accent}` : "3px solid transparent",
                    transition: "background .1s",
                  }}
                >
                  <div style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink }}>{b.brand_name}</div>
                  <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"], display: "flex", gap: SPACE.sm }}>
                    <span>v{b.version}</span>
                    {b.brand_type && <span>{b.brand_type}</span>}
                    {!b.is_active && <span style={{ color: K.danger }}>{t("inactive")}</span>}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Right panel — form */}
          <div style={{ flex: 1, minHeight: 0, overflowY: "auto", padding: FRAME_PADDING /* the kit PageFrame padding: this pane scrolls on its own */ }}>
            {!isNew && !selected ? (
              <div style={{ paddingTop: SPACE["5xl"], textAlign: "center", color: K.muted, fontSize: TYPE.body }}>
                {t("selectBefore")}<strong>{t("new")}</strong>{t("selectAfter")}
              </div>
            ) : (
              <>
                {!canEdit && (
                  <div data-testid="brand-read-only" style={{
                    marginBottom: SPACE.lg, padding: `${SPACE.sm} ${SPACE.lg}`, borderRadius: 8,
                    background: K.accentTint, border: `1px solid ${K.line}`, fontSize: TYPE.small, color: K.body,
                  }}>
                    {t("readOnlyRole")}
                  </div>
                )}

                {/* Read-only banner when viewing old version */}
                {viewingOld && (
                  <div style={{
                    marginBottom: SPACE.lg, padding: `${SPACE.sm} ${SPACE.lg}`, borderRadius: 8,
                    background: K.amberSoft, border: `1px solid ${KX.amberBorder}`,
                    display: "flex", justifyContent: "space-between", alignItems: "center",
                  }}>
                    <span style={{ fontSize: TYPE.small, color: K.amber, fontWeight: 500 }}>
                      {t("readOnlyVersion", viewingVersion ?? 0)}
                    </span>
                    <LinkButton tone="inherit" size="sm" onClick={exitVersionView}
                      style={{ color: K.amber, textDecoration: "underline" }}>
                      {t("backToCurrent")}
                    </LinkButton>
                  </div>
                )}

                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: SPACE.xl }}>
                  <div>
                    <div style={{ fontFamily: serif, fontSize: TYPE.h1, fontWeight: 500, color: K.ink, letterSpacing: "-0.01em" }}>
                      {isNew ? t("newBrand") : selected}
                    </div>
                    {!isNew && detail && (
                      <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE.xs }}>
                        v{viewedEntry ? viewedEntry.version : detail.version} · {(viewedEntry ? viewedEntry.updated_at : detail.updated_at)?.slice(0, 10) || "—"}
                        {(viewedEntry ? viewedEntry.is_active : detail.is_active)
                          ? <span style={{ color: K.success, marginLeft: SPACE.sm }}>{t("activeDot")}</span>
                          : <span style={{ color: K.danger, marginLeft: SPACE.sm }}>{t("inactiveDot")}</span>}
                      </div>
                    )}
                  </div>
                  {!isNew && selected && !isReadOnly && (
                    <Button size="sm" variant="danger" onClick={deleteBrand} disabled={deleting}>
                      <Trash2 size={12} /> {deleting ? t("deleting") : t("delete")}
                    </Button>
                  )}
                </div>

                <Section style={{ marginBottom: space(5) }}>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 260px), 1fr))", gap: `0 ${SPACE.xl}` }}>
                    <Field label={t("fBrandName")}>
                      <Input
                        value={form.brand_name}
                        onChange={e => upd("brand_name", e.target.value)}
                        disabled={!isNew || isReadOnly}
                        placeholder={t("phBrandName")}
                        style={{ ...inputStyle, opacity: (isNew && !isReadOnly) ? 1 : 0.6 }}
                      />
                    </Field>
                    <Field label={t("fBrandType")}>
                      <Input
                        value={form.brand_type}
                        onChange={e => upd("brand_type", e.target.value)}
                        placeholder={t("phBrandType")}
                        style={{ ...inputStyle, opacity: isReadOnly ? 0.7 : 1 }}
                        readOnly={isReadOnly}
                      />
                    </Field>
                  </div>

                  <Field label={t("fCoreIdea")}>
                    <Textarea
                      value={form.core_idea}
                      onChange={e => upd("core_idea", e.target.value)}
                      rows={2}
                      placeholder={t("phCoreIdea")}
                      style={{ ...textareaStyle, opacity: isReadOnly ? 0.7 : 1 }}
                      readOnly={isReadOnly}
                    />
                  </Field>

                  <Field label={t("fTargetMarkets")}>
                    <TagsInput
                      value={form.target_markets}
                      onChange={v => upd("target_markets", v)}
                      placeholder={t("phTargetMarkets")}
                      readOnly={isReadOnly}
                    />
                  </Field>

                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 260px), 1fr))", gap: `0 ${SPACE.xl}` }}>
                    <Field label={t("fSegment")}>
                      <Textarea
                        value={form.customer_segment}
                        onChange={e => upd("customer_segment", e.target.value)}
                        rows={3}
                        placeholder={t("phSegment")}
                        style={{ ...textareaStyle, opacity: isReadOnly ? 0.7 : 1 }}
                        readOnly={isReadOnly}
                      />
                    </Field>
                    <Field label={t("fMindset")}>
                      <Textarea
                        value={form.customer_mindset}
                        onChange={e => upd("customer_mindset", e.target.value)}
                        rows={3}
                        placeholder={t("phMindset")}
                        style={{ ...textareaStyle, opacity: isReadOnly ? 0.7 : 1 }}
                        readOnly={isReadOnly}
                      />
                    </Field>
                  </div>

                  <Field label={t("fTone")}>
                    <TagsInput
                      value={form.tone_of_voice}
                      onChange={v => upd("tone_of_voice", v)}
                      placeholder={t("phTone")}
                      readOnly={isReadOnly}
                    />
                  </Field>

                  <Field label={t("fStyle")}>
                    <Textarea
                      value={form.writing_style}
                      onChange={e => upd("writing_style", e.target.value)}
                      rows={3}
                      placeholder={t("phStyle")}
                      style={{ ...textareaStyle, opacity: isReadOnly ? 0.7 : 1 }}
                      readOnly={isReadOnly}
                    />
                  </Field>

                  <Field label={t("fExamples")}>
                    <Textarea
                      value={form.good_examples}
                      onChange={e => upd("good_examples", e.target.value)}
                      rows={4}
                      placeholder={t("phExamples")}
                      style={{ ...textareaStyle, opacity: isReadOnly ? 0.7 : 1 }}
                      readOnly={isReadOnly}
                    />
                  </Field>

                  <Field label={t("fShouldWrite")}>
                    <Textarea
                      value={form.should_write}
                      onChange={e => upd("should_write", e.target.value)}
                      rows={5}
                      placeholder={t("phShouldWrite")}
                      style={{ ...textareaStyle, opacity: isReadOnly ? 0.7 : 1 }}
                      readOnly={isReadOnly}
                    />
                  </Field>

                  <Field label={t("fForbidden")}>
                    <TagsInput
                      value={form.forbidden_words}
                      onChange={v => upd("forbidden_words", v)}
                      placeholder={t("phForbidden")}
                      readOnly={isReadOnly}
                    />
                  </Field>

                  {!isReadOnly && (
                    <div style={{ display: "flex", alignItems: "center", gap: SPACE.md, marginTop: SPACE.sm }}>
                      <Button
                        onClick={save}
                        disabled={saving || !canSave}
                        variant="primary"
                        style={{ background: K.accent, border: `1px solid ${K.accent}` }}
                      >
                        {saving ? t("saving") : isNew ? t("createBrand") : t("saveNewVersion")}
                      </Button>
                      {msg && (
                        <span style={{ fontSize: TYPE.caption, color: msg.ok ? K.success : K.danger }}>{msg.text}</span>
                      )}
                    </div>
                  )}

                  {viewingOld && (
                    <div style={{ display: "flex", alignItems: "center", gap: SPACE.md, marginTop: SPACE.sm }}>
                      {canEdit && <Button
                        onClick={() => activateVersion(viewingVersion!)}
                        disabled={activating || detail?.history.find(h => h.version === viewingVersion)?.is_active}
                        variant="primary"
                        style={{ background: K.accent, border: `1px solid ${K.accent}` }}
                      >
                        {activating ? t("activating") : t("setActiveV", viewingVersion ?? 0)}
                      </Button>}
                      <Button variant="secondary" onClick={exitVersionView}>{t("cancel")}</Button>
                      {msg && (
                        <span style={{ fontSize: TYPE.caption, color: msg.ok ? K.success : K.danger }}>{msg.text}</span>
                      )}
                    </div>
                  )}
                </Section>

                {/* Version history */}
                {!isNew && detail && detail.history.length > 1 && (
                  <Section>
                    <Pressable
                      onClick={() => setHistoryOpen(!historyOpen)}
                      aria-expanded={historyOpen}
                      style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}
                    >
                      <span style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, textTransform: "uppercase" as const, letterSpacing: "0.08em" }}>{t("history", detail.history.length)}</span>
                      {historyOpen ? <ChevronUp size={14} color={K.muted} /> : <ChevronDown size={14} color={K.muted} />}
                    </Pressable>
                    {historyOpen && (
                      <div style={{ marginTop: SPACE.md }}>
                        {detail.history.map(v => (
                          <div key={v.version} style={{
                            display: "flex", justifyContent: "space-between", alignItems: "center",
                            padding: `${SPACE.sm} 0`, borderBottom: `1px solid ${K.line}`,
                          }}>
                            <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center" }}>
                              <span style={{ fontSize: TYPE.small, fontWeight: 500 }}>v{v.version}</span>
                              <span style={{ fontSize: TYPE.caption, color: K.muted }}>{v.updated_at?.slice(0, 10) || "—"}</span>
                              {v.is_active && (
                                <Badge tone="accent" dot={false}>{t("active")}</Badge>
                              )}
                            </div>
                            <div style={{ display: "flex", gap: SPACE.xs }}>
                              <Button size="sm" variant="ghost" onClick={() => viewVersion(v)}>
                                {t("view")}
                              </Button>
                              {canEdit && !v.is_active && (
                                <Button size="sm" variant="secondary" onClick={() => activateVersion(v.version)} disabled={activating}>
                                  {t("setActive")}
                                </Button>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </Section>
                )}
              </>
            )}
          </div>
        </div>
  );
}
