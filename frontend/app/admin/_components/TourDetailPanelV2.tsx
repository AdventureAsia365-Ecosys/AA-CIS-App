"use client";

import React, { useState, useEffect, useMemo } from "react";
import { X, ChevronRight } from "lucide-react";
import {
  formatUsd, K, KX, AiNotice, Badge, Button, ButtonGroup, DataTable, IconButton, Tabs, ToastProvider, mono, sans, serif,
  useAdminIdentity, useCanWrite, useConfirm, useFormat, useT, useToast, Input, Textarea, type ColumnDef, SPACE, TYPE, space, NEG_HAIRLINE,
} from "../../_kit";
import { tourTraceHref } from "@/lib/aiGateway";
import { M } from "./tour.messages";
import { scoreTone, type ScoreBands } from "@/lib/qualityThresholds";
import { useScoreBands } from "./useQualityThresholds";
import { SubjectLabelSection } from "../tenant-qa/quality/PieceLabel";
import { can } from "@/lib/rbac";
import { holdsPublishCap, modeRefusal, noteRefusal, showPublish } from "@/lib/publishRefusal";
import { useContentPublishMode } from "../../_kit/useSessionAccess";
import { ApprovalNote } from "./ApprovalNote";
import Link from "next/link";
import { CW_PAGE } from "@/lib/contentWorkspace";
import TourDraftEditor from "./TourDraftEditor";
import TourFactDraft from "./TourFactDraft";
import { D as DRAFT_M } from "./tourDraft.messages";
import type { TourDetailFull, HistoryRow, VersionContent } from "./tourDetail.types";
export type { JudgeMeta, TourDetailFull } from "./tourDetail.types";

// ── Helpers ────────────────────────────────────────────────────────────────────
export function scoreColor(s: number | null | undefined, bands: ScoreBands | null | undefined): string {
  const tone = scoreTone(s, bands);
  return tone === "success" ? K.success : tone === "warning" ? K.amber : tone === "danger" ? K.danger : K.muted2;
}

/** "just now" / "5m ago" / "3h ago", then the date — in the UI language. */
function useRelTime(): (iso: string | null) => string {
  const t = useT(M);
  const { formatDate } = useFormat();
  return (iso) => {
    if (!iso) return "—";
    const diff = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
    if (diff < 60) return t("justNow");
    if (diff < 3600) return t("minutesAgo", Math.floor(diff / 60));
    if (diff < 86400) return t("hoursAgo", Math.floor(diff / 3600));
    return formatDate(iso);
  };
}

function modelShort(m: string | null | undefined): string {
  if (!m) return "—";
  if (m.startsWith("gpt")) return m;
  return m.split(".").pop()?.replace(/-v\d+:\d+$/, "") ?? m;
}

function arrayToText(arr: string[] | null | undefined): string {
  return (arr || []).join("\n");
}
function textToArray(text: string): string[] {
  return text.split("\n").map(s => s.trim()).filter(Boolean);
}
function arrayToComma(arr: string[] | null | undefined): string {
  return (arr || []).join(", ");
}
function commaToArray(text: string): string[] {
  return text.split(",").map(s => s.trim()).filter(Boolean);
}

function FieldHint({ text }: { text?: string }) {
  return text ? <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"] }}>{text}</div> : null;
}

/** AA-1146: the fields of the source tour the role changed and may write (price_raw only with reference_price.write). */
function changedRaw(draft: Record<string, string>, raw: TourDetailFull["raw"] | undefined, canEditPrice: boolean) {
  const body: Record<string, string | string[]> = {};
  for (const [k, v] of Object.entries(draft)) {
    const before = k === "src_highlights" ? arrayToText(raw?.src_highlights) : rawText(raw, k);
    if (v === before || (k === "price_raw" && !canEditPrice)) continue;
    body[k] = k === "src_highlights" ? textToArray(v) : v;
  }
  return body;
}

function priceHintText(canEditPrice: boolean, text: string): string | undefined {
  return canEditPrice ? undefined : text;
}

function rawText(raw: TourDetailFull["raw"] | undefined, k: string): string {
  return String((raw as unknown as Record<string, unknown> | undefined)?.[k] ?? "");
}

/** AA-1148: a hand-made tour's facts are edited in the content workspace (the API refuses a drawer edit with 409
 * manual_tour_use_workspace); only the price text stays editable here. */
function rawEditable(roleMayEdit: boolean, detail: TourDetailFull | null): boolean {
  return roleMayEdit && detail?.raw?.entry_origin !== "manual";
}

function rawReadOnlyText(detail: TourDetailFull | null, roleText: string, handMadeText: string): string {
  return detail?.raw?.entry_origin === "manual" ? handMadeText : roleText;
}

function HandMadeNote({ tourId, detail, text, open }: {
  tourId: string; detail: TourDetailFull | null; text: string; open: string;
}) {
  if (detail?.raw?.entry_origin !== "manual") return null;
  return (
    <div data-testid="hand-made-note" style={{ border: `1px solid ${K.line}`, borderRadius: 8, padding: `${SPACE.sm} ${SPACE.md}`,
      marginBottom: SPACE.md, fontSize: TYPE.small, background: K.panel, color: K.ink }}>
      {text}{" "}
      <Link href={`${CW_PAGE}/${tourId}`} style={{ color: K.accentDeep, fontWeight: 600 }}>{open}</Link>
    </div>
  );
}

function RawSaveBar({ canEdit, saving, onSave, labels }: {
  canEdit: boolean; saving: boolean; onSave: () => void; labels: { saving: string; saveAll: string; readOnly: string };
}) {
  if (!canEdit) return <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE.sm }}>{labels.readOnly}</div>;
  return (
    <div style={{ display: "flex", justifyContent: "flex-end", marginTop: SPACE.sm }}>
      <Button variant="primary" onClick={onSave} disabled={saving}>{saving ? labels.saving : labels.saveAll}</Button>
    </div>
  );
}

// ── EditableField ─────────────────────────────────────────────────────────────

function EditableField({ label, initialValue, onSave, onChange, rows, charLimit, placeholder, readOnly, hint }: {
  label: string;
  initialValue: string;
  onSave: (v: string) => Promise<void>;
  onChange?: (v: string) => void;
  rows?: number;
  charLimit?: number;
  placeholder?: string;
  // AA-1146: a field the caller's role may not change is shown read-only (the backend refuses it anyway)
  readOnly?: boolean;
  hint?: string;
}) {
  const t = useT(M);
  const [value, setValue] = useState(initialValue);
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [lastSaved, setLastSaved] = useState(initialValue);
  // A new initialValue (the tour reloaded) resets the box while rendering (React's "adjust state on a prop change";
  // was an effect, AA-1006).
  const [prevInitial, setPrevInitial] = useState(initialValue);
  if (initialValue !== prevInitial) {
    setPrevInitial(initialValue);
    setValue(initialValue);
    setLastSaved(initialValue);
  }

  async function handleBlur() {
    if (value === lastSaved || state === "saving") return;   // a read-only box never changes
    setState("saving");
    try {
      await onSave(value);
      setLastSaved(value);
      setState("saved");
      setTimeout(() => setState("idle"), 2000);
    } catch {
      setState("error");
      setTimeout(() => setState("idle"), 3000);
    }
  }

  function handleChange(v: string) {
    setValue(v);
    onChange?.(v);
  }

  const inputStyle: React.CSSProperties = {
    width: "100%", padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: 7,
    border: `1px solid ${state === "error" ? K.danger : K.line}`,
    background: K.card, fontSize: TYPE.small, color: K.ink, fontFamily: sans,
    boxSizing: "border-box",
    resize: rows ? "vertical" : "none",
    outline: "none",
    lineHeight: 1.5,
  };

  const statusText = state === "saving" ? t("saving") : state === "saved" ? t("saved") : state === "error" ? t("saveFailed") : "";
  const statusColor = state === "saving" ? K.amber : state === "saved" ? K.success : state === "error" ? K.danger : "transparent";

  return (
    <div style={{ marginBottom: SPACE.md }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: SPACE.xs }}>
        <span style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, textTransform: "uppercase", letterSpacing: "0.1em" }}>
          {label}
        </span>
        <span style={{ fontSize: TYPE.caption, color: statusColor }}>{statusText}</span>
      </div>
      {charLimit && (
        <div style={{ fontSize: TYPE.caption, textAlign: "right", marginBottom: SPACE["2xs"], color: value.length > charLimit * 0.9 ? K.amber : K.muted2 }}>
          {value.length}/{charLimit}
        </div>
      )}
      {rows ? (
        <Textarea
          value={value}
          rows={rows}
          onChange={e => handleChange(e.target.value)}
          onBlur={handleBlur}
          placeholder={placeholder}
          readOnly={readOnly}
          style={inputStyle}
        />
      ) : (
        <Input
          type="text"
          value={value}
          onChange={e => handleChange(e.target.value)}
          onBlur={handleBlur}
          placeholder={placeholder}
          readOnly={readOnly}
          style={inputStyle}
        />
      )}
      <FieldHint text={hint} />
    </div>
  );
}

// ── TourDetailPanelV2 ─────────────────────────────────────────────────────────

// ── SEO Keywords panel (AA-203) ─────────────────────────────────────────────

interface KeywordIdea {
  keyword: string;
  search_volume: number | null;
  competition: string | number | null;
  competition_index: number | null;
  cpc: number | null;
}

interface SeoContextResponse {
  has_data: boolean;
  seed: string | null;
  buyer_market: string | null;
  buyer_market_location_code: number | null;
  keyword_ideas: KeywordIdea[];
  top_keywords: string[];
  people_also_ask: string[];
  related_keywords: string[];
  fetched_at: string | null;
  notes?: string;
}


function compNumeric(k: KeywordIdea): number {
  if (k.competition_index != null) return k.competition_index;
  if (typeof k.competition === "number") return k.competition;
  if (typeof k.competition === "string") {
    return ({ LOW: 1, MEDIUM: 2, HIGH: 3 } as Record<string, number>)[k.competition.toUpperCase()] ?? -1;
  }
  return -1;
}
function compDisplay(k: KeywordIdea): string {
  if (k.competition_index != null) return String(k.competition_index);
  if (k.competition != null) return String(k.competition);
  return "—";
}
function fmtVolume(v: number | null): string {
  return v == null ? "—" : v.toLocaleString("en-US");
}

function SeoKeywordsPanel({ tourId }: { tourId: string }) {
  const t = useT(M);
  const rel = useRelTime();
  // The answer for the tour it was fetched for: another tour shows the loader until its own answer arrives.
  const [res, setRes] = useState<{ tourId: string; data: SeoContextResponse | null; error: boolean } | null>(null);
  const loading = res?.tourId !== tourId;
  const data = loading ? null : res.data;
  const error = !loading && res.error;

  useEffect(() => {
    let alive = true;
    fetch(`/api/admin/tours/${tourId}/seo-context`)
      .then(r => r.json())
      .then(d => { if (alive) setRes({ tourId, data: d, error: false }); })
      .catch(() => { if (alive) setRes({ tourId, data: null, error: true }); });
    return () => { alive = false; };
  }, [tourId]);

  // Highest search volume first; a header click re-sorts in the kit table (keyword A–Z, numbers high to low).
  const sorted = useMemo(
    () => [...(data?.keyword_ideas || [])]
      .sort((a, b) => (b.search_volume ?? -1) - (a.search_volume ?? -1))
      .map((k, i) => ({ ...k, rowId: `${k.keyword}-${i}` })),
    [data],
  );
  const columns = useMemo<ColumnDef<KeywordIdea & { rowId: string }, unknown>[]>(() => [
    { id: "keyword", header: t("colKeyword"), accessorFn: (k) => (k.keyword || "").toLowerCase(),
      cell: ({ row }) => <span style={{ color: K.ink }}>{row.original.keyword}</span> },
    { id: "volume", header: t("colVolume"), accessorFn: (k) => k.search_volume ?? -1, sortDescFirst: true,
      meta: { align: "right" },
      cell: ({ row }) => <span style={{ fontFamily: mono, color: K.body }}>{fmtVolume(row.original.search_volume)}</span> },
    { id: "competition", header: t("colCompetition"), accessorFn: (k) => compNumeric(k), sortDescFirst: true,
      meta: { align: "right" },
      cell: ({ row }) => <span style={{ color: K.muted }}>{compDisplay(row.original)}</span> },
    { id: "cpc", header: t("colCpc"), accessorFn: (k) => k.cpc ?? -1, sortDescFirst: true, meta: { align: "right" },
      cell: ({ row }) => <span style={{ fontFamily: mono, color: K.accentDeep }}>{formatUsd(row.original.cpc, { form: "unit" })}</span> },
  ], [t]);

  if (loading) {
    return <div style={{ textAlign: "center", padding: SPACE["3xl"], color: K.muted }}>{t("loadingSeo")}</div>;
  }
  if (error) {
    return <div style={{ textAlign: "center", padding: SPACE["3xl"], color: K.danger }}>{t("seoFailed")}</div>;
  }
  if (!data || !data.has_data) {
    return (
      <div style={{ textAlign: "center", padding: SPACE["4xl"], color: K.muted, fontSize: TYPE.small }}>
        {t("noSeoData")}
      </div>
    );
  }

  return (
    <div>
      {/* Header — seed + buyer market + fetched_at */}
      <div style={{
        display: "flex", gap: SPACE.lg, flexWrap: "wrap", padding: `${SPACE.sm} ${SPACE.md}`,
        background: K.bg, borderRadius: 8, marginBottom: SPACE.lg, fontSize: TYPE.caption, color: K.muted,
      }}>
        <span>{t("seed")}: <strong style={{ color: K.ink }}>{data.seed || "—"}</strong></span>
        <span>
          {t("buyerMarket")}: <strong style={{ color: K.ink }}>{data.buyer_market || "—"}</strong>
          {data.buyer_market_location_code != null && (
            <span style={{ color: K.muted2 }}> ({data.buyer_market_location_code})</span>
          )}
        </span>
        <span>{t("fetched")}: <strong style={{ color: K.ink }}>{rel(data.fetched_at)}</strong></span>
        <span>{t("ideas")}: <strong style={{ color: K.ink }}>{data.keyword_ideas.length}</strong></span>
      </div>

      {sorted.length === 0 ? (
        <div style={{ textAlign: "center", padding: SPACE["3xl"], color: K.muted, fontSize: TYPE.small }}>
          {t("noIdeas")}
        </div>
      ) : (
        <DataTable<KeywordIdea & { rowId: string }>
          tableId="tour-seo-keywords"
          data={sorted}
          columns={columns}
          getRowId={(k) => k.rowId}
          searchable={false}
          paginate={false}
          compact
        />
      )}
    </div>
  );
}

type PanelProps = {
  tourId: string;
  tourName: string;
  rewriteCount?: number;
  onClose: () => void;
};

/** The tour detail slide-over. A new tour remounts the panel (fresh state, its own load), and the kit toasts of the
 *  panel's saves show in its own provider. */
export function TourDetailPanelV2(props: PanelProps) {
  return (
    <ToastProvider>
      <TourDetailPanel key={props.tourId} {...props} />
    </ToastProvider>
  );
}

function TourDetailPanel({ tourId, tourName, rewriteCount = 0, onClose }: PanelProps) {
  const bands = useScoreBands();
  const t = useT(M);
  const toast = useToast();
  const { confirm, confirmDialog } = useConfirm();
  const { isAdmin, role } = useAdminIdentity();
  const td = useT(DRAFT_M);
  // AA-1146: the source tour's fields follow the role (content.write); the price text only reference_price.write (D5)
  const roleMayEditRaw = can(role, "content.write");
  const canEditPrice = can(role, "reference_price.write");
  // AA-1407: Make current is a publish (promote: content.publish or review.act, then the publish gate). History rows
  // carry no per-version flag, so the session's publish mode decides; a refused promote shows who approves instead.
  const publishMode = useContentPublishMode();
  const promoteRefusal = publishMode === undefined ? undefined : modeRefusal(publishMode);
  const mayPromote = showPublish(useCanWrite(["content.publish", "review.act"]), promoteRefusal);
  const promoteNote = noteRefusal(holdsPublishCap(role), promoteRefusal);
  const priceHint = priceHintText(canEditPrice, td("priceReadOnly"));
  const rel = useRelTime();
  const [detail, setDetail] = useState<TourDetailFull | null>(null);
  const canEditRaw = rawEditable(roleMayEditRaw, detail);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<"original" | "rewrite" | "history" | "seo" | "published">("original");
  // null = not loaded: opening the History tab clears it, so the tab always shows fresh rows.
  const [historyRows, setHistoryRows] = useState<HistoryRow[] | null>(null);
  const history = historyRows ?? [];
  const loadingHistory = tab === "history" && historyRows === null;
  const [selectedVersion, setSelectedVersion] = useState<VersionContent | null>(null);
  const [loadingVersion, setLoadingVersion] = useState(false);
  const [promoting, setPromoting] = useState(false);
  const [rawDraft, setRawDraft] = useState<Record<string, string>>({});
  const [savingAll, setSavingAll] = useState(false);

  useEffect(() => {
    fetch(`/api/admin/tours/${tourId}/detail`)
      .then(r => r.json())
      .then(d => {
        setDetail(d);
        const r = d?.raw ?? {};
        setRawDraft({
          src_name: r.src_name ?? "",
          country: r.country ?? "",
          duration: r.duration ?? "",
          group_size: r.group_size ?? "",
          price_raw: r.price_raw ?? "",
          period: r.period ?? "",
          provider: r.provider ?? "",
          src_summary: r.src_summary ?? "",
          src_highlights: arrayToText(r.src_highlights),
          src_itineraries: r.src_itineraries ?? "",
          src_description: r.src_description ?? "",
          inclusions: r.inclusions ?? "",
          exclusions: r.exclusions ?? "",
        });
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [tourId]);

  useEffect(() => {
    if (tab !== "history" || historyRows !== null) return;
    let alive = true;
    fetch(`/api/admin/tours/${tourId}/history`)
      .then(r => r.json())
      .then(d => { if (alive) setHistoryRows(d.history || []); })
      .catch(() => { if (alive) setHistoryRows([]); });
    return () => { alive = false; };
  }, [tab, tourId, historyRows]);

  function openTab(next: typeof tab) {
    if (next === "history") setHistoryRows(null);
    setTab(next);
  }

  const showToast = (msg: string, type: "success" | "error") => toast[type](msg, 3000);

  async function loadVersion(versionNum: number) {
    setLoadingVersion(true);
    setSelectedVersion(null);
    try {
      const r = await fetch(`/api/admin/tours/${tourId}/versions/${versionNum}`);
      if (r.ok) setSelectedVersion(await r.json());
    } finally { setLoadingVersion(false); }
  }

  async function promoteVersion(versionNum: number) {
    if (!(await confirm({ title: t("promoteConfirm", versionNum), objectLabel: t("tourObject"), object: tourName,
      consequence: t("promoteConsequence"), confirmLabel: t("promoteAction") }))) return;   // AA-1217: the kit confirm
    setPromoting(true);
    try {
      const r = await fetch(`/api/admin/tours/${tourId}/versions/${versionNum}/promote`, { method: "POST" });
      if (r.ok) {
        showToast(t("promoted", versionNum), "success");
        setHistoryRows(prev => prev && prev.map(h => ({ ...h })));
      } else {
        // AA-645: 409 = version not approved / source not live; the API says which.
        const err = await r.json().catch(() => ({}));
        showToast(typeof err.detail === "string" && err.detail ? err.detail : t("promoteFailed"), "error");
      }
    } finally { setPromoting(false); }
  }

  async function saveRaw(field: string, value: string | string[]) {
    const res = await fetch(`/api/admin/tours/${tourId}/raw`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ [field]: value }),
    });
    if (!res.ok) { showToast(t("saveFailed"), "error"); throw new Error("Save failed"); }
    showToast(t("savedToast"), "success");
  }

  async function saveAllRaw() {
    setSavingAll(true);
    try {
      const body = changedRaw(rawDraft, detail?.raw, canEditPrice);
      if (Object.keys(body).length === 0) { showToast(t("allSaved"), "success"); return; }
      const res = await fetch(`/api/admin/tours/${tourId}/raw`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) { showToast(t("saveFailed"), "error"); return; }
      showToast(t("allSaved"), "success");
    } finally { setSavingAll(false); }
  }

  async function saveGenerated(field: string, value: string | string[]) {
    const genId = detail?.generated?.id;
    if (!genId) { showToast(t("noGenerated"), "error"); throw new Error("No generated content"); }
    const res = await fetch(`/api/admin/tours/${tourId}/generated/${genId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ [field]: value }),
    });
    if (!res.ok) { showToast(t("saveFailed"), "error"); throw new Error("Save failed"); }
    showToast(t("savedToast"), "success");
  }

  const historyColumns: ColumnDef<HistoryRow, unknown>[] = [
    { id: "version", header: t("hVersion"), accessorFn: (h) => h.version_num, cell: ({ row: { original: h } }) => {
      const isActive = selectedVersion?.version_num === h.version_num;
      return (
        <span style={{ fontSize: TYPE.caption, padding: `${SPACE["2xs"]} ${SPACE.sm}`, borderRadius: 10, background: isActive ? K.accent : K.accentTint, color: isActive ? KX.onAccent : K.accentDeep, fontWeight: 600 }}>
          v{h.version_num}
        </span>
      );
    } },
    { id: "model", header: t("hModel"), accessorFn: (h) => modelShort(h.model_editorial),
      cell: ({ getValue }) => <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.muted }}>{String(getValue())}</span> },
    // AA-318: the prompt version (sha256[:8], AA-289) as a mono pill; a change between rows is the regression signal.
    { id: "prompt", header: t("hPrompt"), accessorFn: (h) => h.prompt_version ?? "", cell: ({ row: { original: h } }) => (
      h.prompt_version ? (
        <span style={{ fontFamily: mono, fontSize: TYPE.caption, padding: `${SPACE["2xs"]} ${SPACE.xs}`, borderRadius: 8, background: K.line2, color: K.ink2 }} title={`prompt_version ${h.prompt_version}`}>
          {h.prompt_version}
        </span>
      ) : <span style={{ color: K.muted2 }}>—</span>
    ) },
    { id: "brandV", header: t("hBrandV"), enableSorting: false, cell: ({ row: { original: h } }) => (
      h.brand_rules_version != null
        ? <span style={{ padding: `${SPACE["2xs"]} ${SPACE.xs}`, borderRadius: 8, background: K.accentTint, color: K.accentDeep, fontWeight: 600, fontSize: TYPE.caption }}>{h.brand_name ? `${h.brand_name} · v${h.brand_rules_version}` : `v${h.brand_rules_version}`}</span>
        : <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>—</span>
    ) },
    { id: "overall", header: t("hOverall"), accessorFn: (h) => h.score_overall ?? undefined, sortUndefined: "last", cell: ({ row: { original: h } }) => (
      <span style={{ fontWeight: 700, color: scoreColor(h.score_overall, bands) }}>{h.score_overall != null ? h.score_overall.toFixed(1) : "—"}</span>
    ) },
    { id: "brand", header: t("hBrand"), accessorFn: (h) => h.score_brand ?? undefined, sortUndefined: "last", cell: ({ row: { original: h } }) => (
      <span style={{ color: scoreColor(h.score_brand, bands) }}>{h.score_brand != null ? h.score_brand.toFixed(1) : "—"}</span>
    ) },
    { id: "seo", header: t("hSeo"), accessorFn: (h) => h.score_seo ?? undefined, sortUndefined: "last", cell: ({ row: { original: h } }) => (
      <span style={{ color: scoreColor(h.score_seo, bands) }}>{h.score_seo != null ? h.score_seo.toFixed(1) : "—"}</span>
    ) },
    { id: "cost", header: t("hCost"), accessorFn: (h) => h.cost_usd ?? undefined, sortUndefined: "last", cell: ({ row: { original: h } }) => (
      <span style={{ color: K.accentDeep }}>{formatUsd(h.cost_usd, { form: "unit" })}</span>
    ) },
    { id: "date", header: t("hDate"), accessorFn: (h) => h.created_at ?? "", cell: ({ row: { original: h } }) => (
      <span style={{ color: K.muted2, fontSize: TYPE.caption }}>{rel(h.created_at)}</span>
    ) },
    { id: "actions", header: "", enableSorting: false, meta: { hideLabelOnCard: true }, cell: ({ row: { original: h } }) => {
      const isActive = selectedVersion?.version_num === h.version_num;
      return (
        <ButtonGroup label={t("versionActions", h.version_num)} gap="sm">
          <Button size="sm" variant="ghost" disabled={loadingVersion}
            onClick={e => { e.stopPropagation(); loadVersion(h.version_num); }}>
            {loadingVersion && isActive ? "…" : t("viewContent")}
          </Button>
          {mayPromote && (
            <Button size="sm" variant="secondary" disabled={promoting}
              onClick={e => { e.stopPropagation(); promoteVersion(h.version_num); }}>
              {promoting ? "…" : t("makeCurrent")}
            </Button>
          )}
          {!mayPromote && <ApprovalNote code={promoteNote} short testId="history-approval-note" />}
        </ButtonGroup>
      );
    } },
  ];

  const raw = detail?.raw;
  const gen = detail?.generated;
  const pub = detail?.published;

  return (
    <>{confirmDialog}
      {/* Backdrop */}
      <div
        onClick={onClose}
        style={{ position: "fixed", inset: 0, background: KX.scrim, zIndex: 199 }}
      />

      {/* Panel */}
      <div style={{
        position: "fixed", top: 0, right: 0, bottom: 0,
        width: "70vw", background: K.card,
        boxShadow: KX.shadowLg,
        zIndex: 200, display: "flex", flexDirection: "column",
        fontFamily: sans,
      }}>
        {/* Header */}
        <div style={{ padding: `${SPACE.lg} ${SPACE.xl} 0`, borderBottom: `1px solid ${K.line}`, flexShrink: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: SPACE.sm }}>
            <div style={{ flex: 1, paddingRight: SPACE.md }}>
              {/* Badges */}
              <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap", marginBottom: SPACE.xs }}>
                {raw?.country && <Badge tone="info">{raw.country}</Badge>}
                {raw?.pipeline_status && (
                  <Badge tone={raw.pipeline_status === "published" ? "success" : "neutral"}>
                    {raw.pipeline_status}
                  </Badge>
                )}
                {gen?.score_overall != null && (
                  <Badge tone={scoreTone(gen.score_overall, bands) ?? "neutral"}>
                    ★ {gen.score_overall.toFixed(1)}
                  </Badge>
                )}
              </div>
              {/* Name */}
              <div style={{ fontFamily: serif, fontSize: TYPE.h3, fontWeight: 600, color: K.ink, lineHeight: 1.3, marginBottom: SPACE.xs }}>
                {gen?.aa_name || tourName}
              </div>
              {/* Meta */}
              <div style={{ fontSize: TYPE.caption, color: K.muted, display: "flex", gap: SPACE.md, flexWrap: "wrap" }}>
                <span>{t("idShort", tourId.slice(0, 8))}</span>
                {/* AA-804 UI part 3: every paid call of the tour (AI providers is admin only, so is the link). */}
                {isAdmin && (
                  <a href={tourTraceHref(tourId)} data-testid="tour-open-trace" title={t("openTraceTitle")}
                    style={{ color: K.accentDeep, textDecoration: "none" }}>{t("openTrace")}</a>
                )}
                {rewriteCount > 0 && <span>{t("rewritten", rewriteCount)}</span>}
                {pub?.published_at && <span>{t("publishedWhen", rel(pub.published_at))}</span>}
              </div>
            </div>
            <IconButton variant="plain" onClick={onClose} label={t("close")}>
              <X size={18} />
            </IconButton>
          </div>
          {/* Tabs */}
          <Tabs
            variant="underline"
            ariaLabel={t("tabsLabel")}
            gap={8}
            style={{ marginBottom: NEG_HAIRLINE }}
            active={tab}
            onChange={(k) => openTab(k as typeof tab)}
            tabs={[
              { key: "original", label: t("tabOriginal") },
              { key: "rewrite", label: t("tabRewrite"), disabled: !gen },
              { key: "history", label: t("tabHistory") },
              { key: "seo", label: t("tabSeo") },
              { key: "published", label: t("tabPublished"), disabled: !pub },
            ]}
          />
        </div>

        {/* Body */}
        <div style={{ flex: 1, minHeight: 0, overflowY: "auto", padding: `${space(5)} ${SPACE.xl}` }}>
          {loading ? (
            <div style={{ textAlign: "center", padding: SPACE["3xl"], color: K.muted }}>{t("loading")}</div>
          ) : !detail ? (
            <div style={{ textAlign: "center", padding: SPACE["3xl"], color: K.danger }}>{t("detailFailed")}</div>
          ) : tab === "original" ? (
            <div>
              <TourFactDraft tourId={tourId} />
              <HandMadeNote tourId={tourId} detail={detail} text={t("handMadeNote")} open={t("handMadeOpen")} />
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: `0 ${SPACE.xl}` }}>
                <EditableField label={t("fTourName")} initialValue={raw?.src_name || ""} onSave={v => saveRaw("src_name", v)} onChange={v => setRawDraft(d => ({ ...d, src_name: v }))} readOnly={!canEditRaw} />
                <EditableField label={t("fCountry")} initialValue={raw?.country || ""} onSave={v => saveRaw("country", v)} onChange={v => setRawDraft(d => ({ ...d, country: v }))} readOnly={!canEditRaw} />
                <EditableField label={t("fDuration")} initialValue={raw?.duration || ""} onSave={v => saveRaw("duration", v)} onChange={v => setRawDraft(d => ({ ...d, duration: v }))} readOnly={!canEditRaw} />
                <EditableField label={t("fGroupSize")} initialValue={raw?.group_size || ""} onSave={v => saveRaw("group_size", v)} onChange={v => setRawDraft(d => ({ ...d, group_size: v }))} readOnly={!canEditRaw} />
                <EditableField label={t("fPrice")} initialValue={raw?.price_raw || ""} onSave={v => saveRaw("price_raw", v)} onChange={v => setRawDraft(d => ({ ...d, price_raw: v }))} readOnly={!canEditPrice} hint={priceHint} />
                <EditableField label={t("fPeriod")} initialValue={raw?.period || ""} onSave={v => saveRaw("period", v)} onChange={v => setRawDraft(d => ({ ...d, period: v }))} readOnly={!canEditRaw} />
                <EditableField label={t("fProvider")} initialValue={raw?.provider || ""} onSave={v => saveRaw("provider", v)} onChange={v => setRawDraft(d => ({ ...d, provider: v }))} readOnly={!canEditRaw} />
              </div>
              <EditableField label={t("fSummary")} initialValue={raw?.src_summary || ""} onSave={v => saveRaw("src_summary", v)} onChange={v => setRawDraft(d => ({ ...d, src_summary: v }))} rows={6} readOnly={!canEditRaw} />
              <EditableField
                label={t("fHighlightsLines")}
                initialValue={arrayToText(raw?.src_highlights)}
                onSave={v => saveRaw("src_highlights", textToArray(v))}
                onChange={v => setRawDraft(d => ({ ...d, src_highlights: v }))}
                rows={4}
                placeholder={t("fHighlightPlaceholder")}
                readOnly={!canEditRaw}
              />
              <EditableField label={t("fItineraries")} initialValue={raw?.src_itineraries || ""} onSave={v => saveRaw("src_itineraries", v)} onChange={v => setRawDraft(d => ({ ...d, src_itineraries: v }))} rows={10} readOnly={!canEditRaw} />
              <EditableField label={t("fDescription")} initialValue={raw?.src_description || ""} onSave={v => saveRaw("src_description", v)} onChange={v => setRawDraft(d => ({ ...d, src_description: v }))} rows={6} readOnly={!canEditRaw} />
              <EditableField label={t("fInclusions")} initialValue={raw?.inclusions || ""} onSave={v => saveRaw("inclusions", v)} onChange={v => setRawDraft(d => ({ ...d, inclusions: v }))} rows={4} readOnly={!canEditRaw} />
              <EditableField label={t("fExclusions")} initialValue={raw?.exclusions || ""} onSave={v => saveRaw("exclusions", v)} onChange={v => setRawDraft(d => ({ ...d, exclusions: v }))} rows={4} readOnly={!canEditRaw} />
              <RawSaveBar canEdit={canEditRaw} saving={savingAll} onSave={saveAllRaw}
                labels={{ saving: t("saving"), saveAll: t("saveAll"), readOnly: rawReadOnlyText(detail, td("readOnly"), t("handMadeNote")) }} />
            </div>
          ) : tab === "rewrite" ? (
            gen ? (
              <div>
                {/* Info bar */}
                <div style={{
                  display: "flex", gap: SPACE.lg, flexWrap: "wrap", padding: `${SPACE.sm} ${SPACE.md}`,
                  background: K.bg, borderRadius: 8, marginBottom: space(5), fontSize: TYPE.caption, color: K.muted,
                }}>
                  <span>{t("model")}: <strong>{modelShort(gen.model_editorial)}</strong></span>
                  <span>{t("score")}: <strong style={{ color: scoreColor(gen.score_overall, bands) }}>{gen.score_overall?.toFixed(1) ?? "—"}</strong></span>
                  <span>{t("generatedWhen")}: <strong>{rel(gen.created_at)}</strong></span>
                  <span>{t("version")}: <strong>v{gen.version_num}</strong></span>
                </div>
                {/* AA-209: full sub-score breakdown (incl. Quality) + judge-capped flag + brand judge */}
                {(() => {
                  const subs = [gen.score_brand, gen.score_seo, gen.score_structure, gen.score_quality];
                  const vAvg = subs.every(s => s != null)
                    ? (subs as number[]).reduce((a, s) => a + s, 0) / 4 : null;
                  const capped = gen.score_overall != null && vAvg != null && gen.score_overall < vAvg - 0.01;
                  const fmt = (s: number | null) => (s != null ? s.toFixed(1) : "—");
                  const rows: [string, number | null][] = [
                    [t("sOverall"), gen.score_overall], [t("sBrand"), gen.score_brand], [t("sSeo"), gen.score_seo],
                    [t("sStructure"), gen.score_structure], [t("sQuality"), gen.score_quality],
                  ];
                  return (
                    <div style={{ marginBottom: space(5) }}>
                      <div style={{ display: "flex", gap: SPACE.md, flexWrap: "wrap", marginBottom: capped ? SPACE.sm : 0 }}>
                        {rows.map(([label, sc]) => (
                          <span key={label} style={{ fontSize: TYPE.caption, color: K.muted }}>
                            {label}: <strong style={{ color: scoreColor(sc, bands) }}>{fmt(sc)}</strong>
                          </span>
                        ))}
                      </div>
                      {capped && <Badge tone="warning">{t("judgeCapped", fmt(vAvg))}</Badge>}
                      <div style={{ marginTop: SPACE.md, paddingTop: SPACE.md, borderTop: `1px solid ${K.line}` }}>
                        <div style={{ fontSize: TYPE.caption, letterSpacing: "0.1em", textTransform: "uppercase", color: K.muted2, marginBottom: SPACE.xs }}>
                          {t("brandJudge")}
                        </div>
                        <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap" }}>
                          {gen.judge ? (
                            <>
                              <Badge tone="accent">{t("fit", fmt(gen.judge.brand_fit))}</Badge>
                              <Badge tone="accent">{t("distinct", fmt(gen.judge.distinct))}</Badge>
                              <Badge tone={gen.judge.mission_present ? "success" : "danger"}>
                                {t("mission", !!gen.judge.mission_present)}
                              </Badge>
                            </>
                          ) : (
                            <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>{t("notRun")}</span>
                          )}
                          {gen.brand_audit_status && (
                            <Badge tone={gen.brand_audit_status === "pass" ? "success" : "warning"}>
                              {gen.brand_audit_status}
                            </Badge>
                          )}
                        </div>
                        {gen.judge?.feedback && (
                          <div style={{ fontSize: TYPE.caption, color: K.body, lineHeight: 1.6, marginTop: SPACE.sm }}>
                            {gen.judge.feedback}
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })()}
                {/* AA-1033: the generated fields below are AI-written and editable here. */}
                <AiNotice style={{ marginBottom: SPACE.lg }} />
                {/* AA-1146: edits make a draft version (diff, checks, publish through the gate); the old inline
                    editor stays only until the database update of the versions is applied (503). */}
                <TourDraftEditor tourId={tourId} fallback={<>
                <EditableField label={t("fAaName")} initialValue={gen.aa_name || ""} onSave={v => saveGenerated("aa_name", v)} />
                <EditableField label={t("fSubtitle")} initialValue={gen.aa_subtitle || ""} onSave={v => saveGenerated("aa_subtitle", v)} />
                <EditableField label={t("fSummary")} initialValue={gen.aa_summary || ""} onSave={v => saveGenerated("aa_summary", v)} rows={6} />
                <EditableField
                  label={t("fHighlightsLines")}
                  initialValue={arrayToText(gen.aa_highlights)}
                  onSave={v => saveGenerated("aa_highlights", textToArray(v))}
                  rows={4}
                />
                <EditableField label={t("fItineraries")} initialValue={gen.aa_itineraries || ""} onSave={v => saveGenerated("aa_itineraries", v)} rows={10} />
                <EditableField label={t("fSeoTitle")} initialValue={gen.seo_title || ""} onSave={v => saveGenerated("seo_title", v)} charLimit={70} />
                <EditableField label={t("fSeoMeta")} initialValue={gen.seo_meta || ""} onSave={v => saveGenerated("seo_meta", v)} rows={3} charLimit={170} />
                <EditableField
                  label={t("fKeywords")}
                  initialValue={arrayToComma(gen.seo_keywords_used)}
                  onSave={v => saveGenerated("seo_keywords_used", commaToArray(v))}
                  placeholder={t("keywordsPlaceholder")}
                />
                </>} />
                {/* AA-923 WM-32 — the human label of this rewrite (the T9 piece label criteria), admin only */}
                <div style={{ marginTop: space(5), paddingTop: SPACE.md, borderTop: `1px solid ${K.line}` }}>
                  <div style={{ fontSize: TYPE.caption, letterSpacing: "0.1em", textTransform: "uppercase", color: K.muted2, marginBottom: SPACE.xs }}>
                    {t("labelSection")}
                  </div>
                  <SubjectLabelSection subjectType="a1_content" subjectId={gen.id} />
                </div>
              </div>
            ) : (
              <div style={{ textAlign: "center", padding: SPACE["3xl"], color: K.muted }}>{t("noRewrite")}</div>
            )
          ) : tab === "history" ? (
            loadingHistory ? (
              <div style={{ textAlign: "center", padding: SPACE["3xl"], color: K.muted }}>{t("loadingHistory")}</div>
            ) : history.length === 0 ? (
              <div style={{ textAlign: "center", padding: SPACE["3xl"], color: K.muted, fontSize: TYPE.small }}>{t("noRewrites")}</div>
            ) : (
              <div>
                <DataTable<HistoryRow>
                  tableId="tour-rewrite-history"
                  data={history}
                  columns={historyColumns}
                  getRowId={(h) => h.id}
                  onRowClick={(h) => loadVersion(h.version_num)}
                  searchable={false}
                  paginate={false}
                  compact
                />

                {/* Version content preview */}
                {loadingVersion && (
                  <div style={{ marginTop: SPACE.lg, padding: space(5), textAlign: "center", color: K.muted, fontSize: TYPE.small }}>{t("loadingVersion")}</div>
                )}
                {selectedVersion && !loadingVersion && (
                  <div style={{ marginTop: space(5), padding: `${SPACE.lg} ${space(5)}`, background: K.bg, borderRadius: 8, border: `1px solid ${K.line}` }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: SPACE.md }}>
                      <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, textTransform: "uppercase", letterSpacing: "0.08em" }}>
                        v{selectedVersion.version_num} — {modelShort(selectedVersion.model_id)}
                        {selectedVersion.quality_score != null && (
                          <span style={{ marginLeft: SPACE.sm, color: scoreColor(selectedVersion.quality_score, bands) }}>
                            ★ {selectedVersion.quality_score.toFixed(1)}
                          </span>
                        )}
                      </div>
                      {mayPromote ? (
                        <Button size="sm" variant="primary" onClick={() => promoteVersion(selectedVersion.version_num)} disabled={promoting}>
                          {promoting ? t("promoting") : t("makeCurrent")}
                        </Button>
                      ) : <ApprovalNote code={promoteNote} testId="version-view-approval-note" />}
                    </div>
                    {[
                      { label: t("vName"),        val: selectedVersion.aa_name },
                      { label: t("fSubtitle"),    val: selectedVersion.aa_subtitle },
                      { label: t("fSummary"),     val: selectedVersion.aa_summary },
                      { label: t("fItineraries"), val: selectedVersion.aa_itineraries },
                      { label: t("fSeoTitle"),   val: selectedVersion.seo_title },
                      { label: t("fSeoMeta"),    val: selectedVersion.seo_meta },
                    ].map(({ label, val }) => val ? (
                      <div key={label} style={{ marginBottom: SPACE.md }}>
                        <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, textTransform: "uppercase", letterSpacing: "0.08em", marginBottom: SPACE.xs }}>{label}</div>
                        <div style={{ fontSize: TYPE.small, color: K.body, lineHeight: 1.6, whiteSpace: "pre-wrap" }}>{val}</div>
                      </div>
                    ) : null)}
                    {selectedVersion.aa_highlights.length > 0 && (
                      <div style={{ marginBottom: SPACE.md }}>
                        <div style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, textTransform: "uppercase", letterSpacing: "0.08em", marginBottom: SPACE.xs }}>{t("highlights")}</div>
                        <ul style={{ margin: 0, paddingLeft: SPACE.lg, fontSize: TYPE.small, color: K.body }}>
                          {selectedVersion.aa_highlights.map((h, i) => <li key={i}>{h}</li>)}
                        </ul>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          ) : tab === "seo" ? (
            <SeoKeywordsPanel tourId={tourId} />
          ) : (
            /* Published tab */
            pub ? (
              <div style={{ display: "flex", flexDirection: "column", gap: space(5) }}>
                <div>
                  <div style={{ fontSize: TYPE.caption, color: K.muted, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.1em", marginBottom: SPACE.xs }}>{t("publishedName")}</div>
                  <div style={{ fontFamily: serif, fontSize: TYPE.h3, fontWeight: 500, color: K.ink }}>{pub.aa_name}</div>
                </div>
                {pub.aa_subtitle && (
                  <div>
                    <div style={{ fontSize: TYPE.caption, color: K.muted, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.1em", marginBottom: SPACE.xs }}>{t("fSubtitle")}</div>
                    <div style={{ fontSize: TYPE.body, fontStyle: "italic", color: K.body }}>{pub.aa_subtitle}</div>
                  </div>
                )}
                <div>
                  <div style={{ fontSize: TYPE.caption, color: K.muted, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.1em", marginBottom: SPACE.xs }}>{t("qualityScore")}</div>
                  <div style={{ fontFamily: mono, fontSize: TYPE.h1, fontWeight: 700, color: scoreColor(pub.quality_score, bands) }}>
                    {pub.quality_score?.toFixed(1) ?? "—"}
                  </div>
                </div>
                <div>
                  <div style={{ fontSize: TYPE.caption, color: K.muted, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.1em", marginBottom: SPACE.xs }}>{t("publishedAt")}</div>
                  <div style={{ fontSize: TYPE.small, color: K.body }}>{rel(pub.published_at)}</div>
                </div>
                <div style={{ borderTop: `1px solid ${K.line}`, paddingTop: SPACE.lg }}>
                  <a
                    href={`/admin/s1-rewrite?tour_id=${tourId}`}
                    style={{
                      display: "inline-flex", alignItems: "center", gap: SPACE.xs,
                      padding: `${SPACE.sm} ${SPACE.lg}`, borderRadius: 8,
                      background: K.accent, border: `1px solid ${K.accent}`,
                      fontSize: TYPE.small, fontWeight: 600, color: KX.onAccent, textDecoration: "none",
                    }}
                  >
                    {t("rerun")} <ChevronRight size={13} />
                  </a>
                </div>
              </div>
            ) : (
              <div style={{ textAlign: "center", padding: SPACE["3xl"], color: K.muted }}>{t("notPublished")}</div>
            )
          )}
        </div>
      </div>

    </>
  );
}
