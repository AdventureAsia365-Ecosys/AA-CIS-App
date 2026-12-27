"use client";
// app/admin/s1-rewrite/page.tsx — Admin S1 Rewrite v2
// GET  /api/admin/tours                   → all tours with rewrite_count
// GET  /api/admin/s1/runs                 → the rewrite runs and the limits in force (useRewriteRuns)
// POST /api/admin/s1/runs                 → start a run (StartRunDialog); it lives on the server (AA-1305)
// AA-994: every string comes from messages.ts (English default, Vietnamese when picked).

import React, { Suspense, useState, useEffect, useCallback, useRef } from "react";
import { Play, RefreshCw, ArrowRight, Search, Loader2, ChevronRight } from "lucide-react";
import {
  Button, PageFrame, PageFrameBody, PageFrameHeader, PageHeader, useFormat, useT, type Translator, Checkbox, Input, Select,
  K, sans, mono, Section, Badge, LoadingScreen,
  DataTable, Drawer, LinkButton, type ColumnDef, ToastProvider, useToast, useIsPhone, SPACE, TYPE, space, FRAME_INSET,
} from "../../_kit";
import { LoadError } from "../../_kit/core/LoadError";
import { phoneCardColumns } from "@/lib/tableSort";
import { uploadFileName } from "@/lib/uploadFileName";
import { TourDetailPanelV2 } from "../_components/TourDetailPanelV2";
import { CompareModal } from "../_components/CompareModal";
import { Pagination } from "../_components/Pagination";
import AdminLiveWriter from "../_components/AdminLiveWriter";  // AA-667
import { M } from "./messages";
import { toursAtWork, type RunTour } from "./rewriteRun";
import { RR } from "./rewriteRun.messages";
import { RunCard, TourRunBadge } from "./RunCard";
import { StartRunDialog } from "./StartRunDialog";
import { openTourLink, rewriteHere } from "./tourLink";
import { ToursReady } from "./ToursReady";
import { TR } from "./toursReady.messages";
import { useRewriteRuns } from "./useRewriteRuns";

type T = Translator<typeof M.en>;

const TENANT_ID = "00000000-0000-0000-0000-000000000001";
const PAGE_SIZE = 20;

function relativeTime(isoStr: string | null | undefined, t: T, formatDate: (d: string) => string): string {
  if (!isoStr) return "—";
  const diff = Math.floor((Date.now() - new Date(isoStr).getTime()) / 1000);
  if (diff < 60) return t("justNow");
  if (diff < 3600) return t("minutesAgo", Math.floor(diff / 60));
  if (diff < 86400) return t("hoursAgo", Math.floor(diff / 3600));
  return formatDate(isoStr);
}

// ── Types ─────────────────────────────────────────────────────────────────────

interface Tour {
  tour_id: string;
  src_name: string;
  country: string | null;
  pipeline_status: string;
  ingest_at: string | null;
  source_id: string | null;
  batch_id: string | null;
  filename: string | null;
  rewrite_count: number;
  last_rewritten_at: string | null;
  in_review?: boolean;
}

interface BrandSummary {
  id: string;
  brand_name: string;
  brand_type: string | null;
  version: number;
  is_active: boolean;
  updated_at: string | null;
}

// ── Pipeline status badge ─────────────────────────────────────────────────────

function PipelineStatusBadge({ tour }: { tour: Tour }) {
  const t = useT(M);
  const { pipeline_status, rewrite_count } = tour;
  if (pipeline_status === "processing") {
    return (
      <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.caption, color: K.amber }}>
        <Loader2 size={12} style={{ animation: "spin 1s linear infinite" }} /> {t("processing")}
      </span>
    );
  }
  if (pipeline_status === "published") {
    return <Badge tone="success">{t("published")}</Badge>;
  }
  // S218: every other status used to fall through to "Ready" (hitl_rejected tours with a Master).
  if (pipeline_status === "hitl_rejected") return <Badge tone="danger">{t("rejected")}</Badge>;
  if (pipeline_status === "failed") return <Badge tone="danger">{t("failed")}</Badge>;
  if (tour.in_review) return <Badge tone="warning">{t("inReview", rewrite_count)}</Badge>;
  if (pipeline_status === "ingested" && rewrite_count > 0) {
    return <Badge tone="success">{t("readyRewritten", rewrite_count)}</Badge>;
  }
  if (pipeline_status !== "ingested") return <Badge tone="neutral">{pipeline_status}</Badge>;
  return <Badge tone="neutral">{t("ready")}</Badge>;
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function S1RewritePage() {
  // AA-1006: the "rewrite complete" note is a kit toast, painted above the live writer Drawer.
  return (
    <ToastProvider>
      <S1RewritePageInner />
    </ToastProvider>
  );
}

function S1RewritePageInner() {
  const t = useT(M);
  const readyText = useT(TR);
  const tr = t; // the tour table's rows are `t` (the tour), so the table reads the translator as `tr`
  const { formatDate } = useFormat();
  const run = useT(RR);
  const toast = useToast();
  const isPhone = useIsPhone();
  const [tours, setTours]                   = useState<Tour[]>([]);
  const [loading, setLoading]               = useState(true);
  const [selectedIds, setSelectedIds]       = useState<Set<string>>(new Set());
  const [filterCountry, setFilterCountry]   = useState("");
  const [filterFile, setFilterFile]         = useState("");
  const [filterStatus, setFilterStatus]     = useState("");
  const [filterSearch, setFilterSearch]     = useState("");
  const [page, setPage]                     = useState(1);
  const [seoMode, setSeoMode]               = useState("standard");
  // AA-702 / S262 C4 (root ADR 0009 UI "the per-run model_tier select leaves /admin/s1-rewrite"): a run never picks
  // its own model. It sends no model_tier, so the s1_generate route in AI providers › Routing applies (an explicit
  // model_tier would win over the route in LLMClient); the page only shows which model that is.
  const [s1Model, setS1Model]               = useState("");
  const [brandList, setBrandList]           = useState<BrandSummary[]>([]);
  const [brandName, setBrandName]           = useState<string | null>(null);
  const [brandId, setBrandId]               = useState<string | null>(null);
  const [showConfirm, setShowConfirm]       = useState(false);
  const [detailTour, setDetailTour]         = useState<Tour | null>(null);
  const [compareOpen, setCompareOpen]       = useState(false);
  const [toursFailed, setToursFailed]       = useState(false);
  // AA-667: tour whose live writing panel is open ({tourId, jobId, name}).
  const [liveTour, setLiveTour]             = useState<{ tourId: string; jobId: string; name: string } | null>(null);
  useEffect(() => {
    fetch("/api/admin/llm-config")
      .then(r => (r.ok ? r.json() : null))
      .then(d => {
        type StageRow = { stage: string; model_id: string; options?: { model_id: string; label?: string }[] };
        const row = ((d?.stages ?? []) as StageRow[]).find((x) => x.stage === "s1_generate");
        if (!row) return;
        const cur = (row.options ?? []).find((o) => o.model_id === row.model_id);
        setS1Model(cur?.label ?? row.model_id);
      })
      .catch(() => {});
  }, []);

  // AA-1307: a tour chosen by a link or in the ready list: selected, shown alone in the run list, never run by itself.
  const linkRead = useRef(false);
  const pickTour = useCallback((tour: Tour) => {
    setSelectedIds(new Set([tour.tour_id]));
    setFilterCountry(""); setFilterFile(""); setFilterStatus("");
    setFilterSearch(tour.src_name);
    setPage(1);
  }, []);

  // The fetch alone (no state set before the first await), so the mount effect can call it; `loading` starts true.
  const fetchTours = useCallback(() =>
    fetch("/api/admin/tours")
      .then(async (res) => {
        if (!res.ok) throw new Error(await res.text());
        return res.json();
      })
      .then((data) => {
        const list: Tour[] = data.tours || [];
        setTours(list);
        setToursFailed(false);
        // AA-1307: ?tour_id= selects its tour once, on the first answer.
        if (!linkRead.current) openTourLink(window.location.search, list, { pick: pickTour, gone: () => toast.info(readyText("gone")) });
        linkRead.current = true;
      })
      .catch(() => setToursFailed(true))
      .finally(() => setLoading(false)), [pickTour, toast, readyText]);
  const loadTours = useCallback(async () => {
    setLoading(true);
    await fetchTours();
  }, [fetchTours]);

  // AA-1305: the runs come from the server; the tour list is read again when one of their tours has ended.
  const { runs, limits, failed: runsFailed, retrying, reload: reloadRuns } = useRewriteRuns({
    tourEnded: () => void fetchTours(),
    runEnded: (r) => toast.info(run("endedToast", r.counts.done, r.total)),
  });
  const atWork = toursAtWork(runs);
  const openLive = (x: RunTour) => setLiveTour({ tourId: x.tour_id, jobId: x.job_id, name: x.name ?? run("unknownTour") });

  const handleRefresh = useCallback(async () => {
    void reloadRuns();
    await loadTours();
  }, [loadTours, reloadRuns]);

  const loadBrandList = useCallback(() =>
    fetch(`/api/admin/brand-rules?tenant_id=${TENANT_ID}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data == null) return;
        const list: BrandSummary[] = Array.isArray(data) ? data : [];
        setBrandList(list);
        const active = list.find(b => b.is_active) ?? list[0];
        if (active) { setBrandId(active.id); setBrandName(active.brand_name); }
      })
      .catch(() => {}), []);

  useEffect(() => { fetchTours(); loadBrandList(); }, [fetchTours, loadBrandList]);

  const uniqueCountries = Array.from(new Set(
    tours.map(t => t.country).filter((c): c is string => Boolean(c))
  )).sort();
  const uniqueFiles = Array.from(new Set(
    tours.map(t => t.filename).filter((f): f is string => Boolean(f))
  )).sort();

  const filteredTours = tours.filter(t => {
    if (filterCountry && t.country !== filterCountry) return false;
    if (filterFile && t.filename !== filterFile) return false;
    if (filterSearch && !t.src_name.toLowerCase().includes(filterSearch.toLowerCase())) return false;
    if (filterStatus === "published" && t.pipeline_status !== "published") return false;
    if (filterStatus === "ready"     && (t.pipeline_status !== "ingested" || t.in_review)) return false;
    if (filterStatus === "review"    && !t.in_review) return false;
    return true;
  });

  const rewriteFromReady = (tourId: string) => rewriteHere(tourId, tours, {
    pick: (tour) => {
      pickTour(tour);
      toast.info(readyText("selected", tour.src_name));
      document.querySelector('[data-testid="s1-run-list"]')?.scrollIntoView();
    },
  });

  const paginatedTours = filteredTours.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  function handleFilterChange(setter: (v: string) => void, v: string) {
    setter(v);
    setPage(1);
  }

  function selectAll()   { setSelectedIds(new Set(filteredTours.filter(t => !atWork.has(t.tour_id)).map(t => t.tour_id))); }
  function deselectAll() { setSelectedIds(new Set()); }
  const toggleSelected = (tourId: string) =>
    setSelectedIds(prev => { const next = new Set(prev); if (next.has(tourId)) next.delete(tourId); else next.add(tourId); return next; });

  // AA-1006: the tour list is a kit DataTable (the page keeps its own selection, filters and pager).
  const tourColumns: ColumnDef<Tour, unknown>[] = [
    {
      id: "select", enableSorting: false, enableHiding: false, meta: { hideLabelOnCard: true },
      header: () => (
        <Checkbox
          aria-label={tr("selectAll", filteredTours.length)}
          checked={filteredTours.some(x => selectedIds.has(x.tour_id)) && filteredTours.every(x => selectedIds.has(x.tour_id) || atWork.has(x.tour_id))}
          onChange={e => e.target.checked ? selectAll() : deselectAll()}
        />
      ),
      cell: ({ row }) => (
        <span onClick={e => e.stopPropagation()}>
          <Checkbox
            aria-label={row.original.src_name}
            checked={selectedIds.has(row.original.tour_id)}
            onChange={() => toggleSelected(row.original.tour_id)}
            disabled={atWork.has(row.original.tour_id)}
          />
        </span>
      ),
    },
    { id: "name", header: tr("colTourName"), accessorKey: "src_name",
      cell: ({ row }) => <span style={{ fontWeight: 500, color: K.ink }}>{row.original.src_name}</span> },
    { id: "country", header: tr("colCountry"), accessorFn: (x) => x.country ?? "",
      cell: ({ row }) => <span style={{ color: row.original.country ? K.body : K.muted2 }}>{row.original.country || "—"}</span> },
    { id: "file", header: tr("colSourceFile"), accessorFn: (x) => x.filename ?? "",
      cell: ({ row }) => <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.muted }}>{uploadFileName(row.original.filename)}</span> },
    { id: "rewrites", header: tr("colRewrites"), accessorKey: "rewrite_count", meta: { align: "right" },
      cell: ({ row }) => row.original.rewrite_count > 0
        ? <span style={{ fontFamily: mono, fontSize: TYPE.small, fontWeight: 600, color: K.ink }}>{row.original.rewrite_count}</span>
        : <span style={{ color: K.muted2 }}>—</span> },
    { id: "lastRewritten", header: tr("colLastRewritten"), accessorFn: (x) => x.last_rewritten_at ?? "",
      cell: ({ row }) => <span style={{ color: K.muted2, fontSize: TYPE.caption }}>{relativeTime(row.original.last_rewritten_at, tr, formatDate)}</span> },
    { id: "ingested", header: tr("colIngested"), accessorFn: (x) => x.ingest_at ?? "",
      cell: ({ row }) => <span style={{ color: K.muted2, fontSize: TYPE.caption }}>{relativeTime(row.original.ingest_at, tr, formatDate)}</span> },
    { id: "status", header: tr("colStatus"), enableSorting: false, cell: ({ row: { original: x } }) => {
      const now = atWork.get(x.tour_id);
      if (!now) return <PipelineStatusBadge tour={x} />;
      return (
        <div>
          <TourRunBadge tour={now} />
          {/* AA-667: open the live writing panel while this tour is running */}
          {now.status === "running" && (
            <LinkButton size="sm" style={{ marginTop: SPACE.xs, fontSize: TYPE.caption }}
              onClick={(e) => { e.stopPropagation(); openLive(now); }}>
              {run("liveView")}
            </LinkButton>
          )}
        </div>
      );
    } },
    { id: "open", header: "", enableSorting: false, enableHiding: false, meta: { hideLabelOnCard: true },
      cell: () => <ChevronRight size={14} color={K.muted2} /> },
  ];

  const seoModeLabel = (m: string) => ({
    standard:   t("seoStandard"),
    aggressive: t("seoAggressive"),
    minimal:    t("seoMinimal"),
  }[m] ?? m);

  const modelLabel = () => t("settingsDefaultModel", s1Model);

  if (loading) {
    return (
        <PageFrame>
          <LoadingScreen message={t("loadingTours")} />
        </PageFrame>
    );
  }

  return (
    <>
      <PageFrame variant="split" style={{ overflow: "hidden" }}>

        {/* ── Sticky Config Panel ─────────────────────────────────────────── */}
        <PageFrameHeader style={{
          position: "sticky", top: 0, zIndex: 20, background: K.card,
          padding: `${SPACE.md} ${FRAME_INSET}`, /* the kit frame inset (16 px on a phone: the pane rule) */
        }}>
          {/* S252 — flex-wrap, not a fixed 4-column grid: at phone width the three selects and the buttons stack. */}
          <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.md, alignItems: "flex-end" }}>
            <div style={{ flex: "1 1 200px", minWidth: 0 }}>
              <label style={{ fontSize: TYPE.caption, color: K.muted, display: "block", marginBottom: SPACE.xs }}>{t("brandIdentity")}</label>
              <Select
                aria-label={t("brandIdentity")} value={brandId ?? ""}
                onChange={e => {
                  const id = e.target.value || null;
                  setBrandId(id);
                  const picked = brandList.find(b => b.id === id);
                  setBrandName(picked ? picked.brand_name : null);
                }}
                style={{ width: "100%", padding: `${SPACE.sm} ${SPACE.sm}`, borderRadius: 6, border: `1px solid ${K.line}`, fontSize: TYPE.small, fontFamily: sans, background: K.card }}
              >
                {brandList.length === 0 && <option value="">{t("noBrand")}</option>}
                {brandList.map(b => (
                  <option key={b.id} value={b.id}>
                    {b.brand_name} · v{b.version}{b.is_active ? t("active") : ""}
                  </option>
                ))}
              </Select>
            </div>
            <div style={{ flex: "1 1 200px", minWidth: 0 }}>
              <label style={{ fontSize: TYPE.caption, color: K.muted, display: "block", marginBottom: SPACE.xs }}>{t("seoMode")}</label>
              <Select
                aria-label={t("seoMode")} value={seoMode}
                onChange={e => setSeoMode(e.target.value)}
                style={{ width: "100%", padding: `${SPACE.sm} ${SPACE.sm}`, borderRadius: 6, border: `1px solid ${K.line}`, fontSize: TYPE.small, fontFamily: sans, background: K.card }}
              >
                <option value="standard">{t("seoStandardOption")}</option>
                <option value="aggressive">{t("seoAggressiveOption")}</option>
                <option value="minimal">{t("seoMinimalOption")}</option>
              </Select>
            </div>
            <div style={{ flex: "1 1 200px", minWidth: 0 }}>
              <label style={{ fontSize: TYPE.caption, color: K.muted, display: "block", marginBottom: SPACE.xs }}>{t("model")}</label>
              <div data-testid="s1-route-model"
                style={{ padding: `${SPACE.sm} 0`, fontSize: TYPE.small, color: K.ink, fontFamily: sans, overflowWrap: "anywhere" }}>
                {s1Model || "—"}{" "}
                <a href="/admin/ai-gateway?tab=routing" style={{ fontSize: TYPE.caption, color: K.accentDeep }}>{t("routeLink")}</a>
              </div>
            </div>
            <div style={{ display: "flex", gap: SPACE.sm, alignItems: "flex-end", flexWrap: "wrap" }}>
              {selectedIds.size >= 2 && selectedIds.size <= 4 && (
                <Button
                  variant="secondary"
                  size="lg"
                  onClick={() => setCompareOpen(true)}
                  style={{ whiteSpace: "nowrap" as const }}
                >
                  {t("compare", selectedIds.size)}
                </Button>
              )}
              <Button
                variant="primary"
                size="lg"
                disabled={selectedIds.size === 0}
                onClick={() => setShowConfirm(true)}
                style={{
                  background: selectedIds.size === 0 ? K.muted : K.accent,
                  border: `1px solid ${selectedIds.size === 0 ? K.muted : K.accent}`,
                  display: "flex", alignItems: "center", gap: SPACE.sm,
                  whiteSpace: "nowrap" as const,
                  opacity: selectedIds.size === 0 ? 0.5 : 1,
                }}
              >
                <Play size={14} />
                {t("runRewrite", selectedIds.size)}
              </Button>
            </div>
          </div>
        </PageFrameHeader>

        {/* ── Scrollable Content ──────────────────────────────────────────── */}
        <PageFrameBody scroll style={{ paddingTop: SPACE.xl }}>

          {/* Header */}
          <PageHeader
            title={t("title")}
            description={t("toursTotal", tours.length)}
            actions={
              <Button size="sm" variant="ghost" onClick={handleRefresh} style={{ display: "flex", alignItems: "center", gap: SPACE.xs }}>
                <RefreshCw size={13} /> {t("refresh")}
              </Button>
            }
          />

          {/* AA-1305: the rewrite runs, from the server's state */}
          {runsFailed && <LoadError what={run("what")} onRetry={() => void reloadRuns()} retrying={retrying} style={{ marginBottom: SPACE.lg }} />}
          {runs.map((r) => <RunCard key={r.run_id} run={r} onChanged={() => void reloadRuns()} onLive={openLive} />)}

          {/* Filter bar */}
          <Section testId="s1-run-list" style={{ marginBottom: SPACE.lg }} bodyStyle={{ padding: `${SPACE.md} ${SPACE.lg}` }}>
            <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
              <Select
                aria-label={t("colCountry")} value={filterCountry}
                onChange={e => handleFilterChange(setFilterCountry, e.target.value)}
                style={{ padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: 6, border: `1px solid ${K.line}`, fontSize: TYPE.small, fontFamily: sans, background: K.card, minWidth: 140 }}
              >
                <option value="">{t("allCountries")}</option>
                {uniqueCountries.map(c => <option key={c} value={c}>{c}</option>)}
              </Select>

              <Select
                aria-label={t("colSourceFile")} value={filterFile}
                onChange={e => handleFilterChange(setFilterFile, e.target.value)}
                style={{ padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: 6, border: `1px solid ${K.line}`, fontSize: TYPE.small, fontFamily: sans, background: K.card, minWidth: 180 }}
              >
                <option value="">{t("allFiles")}</option>
                {uniqueFiles.map(f => <option key={f} value={f}>{uploadFileName(f)}</option>)}
              </Select>

              <Select
                aria-label={t("colStatus")} value={filterStatus}
                onChange={e => handleFilterChange(setFilterStatus, e.target.value)}
                style={{ padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: 6, border: `1px solid ${K.line}`, fontSize: TYPE.small, fontFamily: sans, background: K.card, minWidth: 130 }}
              >
                <option value="">{t("allStatus")}</option>
                <option value="published">{t("filterPublished")}</option>
                <option value="ready">{t("filterReady")}</option>
                <option value="review">{t("filterReview")}</option>
              </Select>

              <div style={{ display: "flex", alignItems: "center", gap: SPACE.xs, border: `1px solid ${K.line}`, borderRadius: 6, padding: `${SPACE.xs} ${SPACE.sm}`, background: K.card, flex: 1, minWidth: 200 }}>
                <Search size={13} style={{ color: K.muted2, flexShrink: 0 }} />
                <Input
                  aria-label={t("searchTour")} placeholder={t("searchTour")}
                  value={filterSearch}
                  onChange={e => handleFilterChange(setFilterSearch, e.target.value)}
                  style={{ border: "none", outline: "none", fontSize: TYPE.small, fontFamily: sans, width: "100%", background: "transparent" }}
                />
              </div>

              <Button size="sm" variant="ghost" onClick={selectAll}>{t("selectAll", filteredTours.length)}</Button>
              <Button size="sm" variant="ghost" onClick={deselectAll} disabled={selectedIds.size === 0}>{t("deselectAll")}</Button>
            </div>
          </Section>

          {/* Tours table */}
          {toursFailed ? (
            <LoadError what={t("whatTours")} onRetry={() => void loadTours()} style={{ marginBottom: space(5) }} />
          ) : tours.length === 0 ? (
            <Section bodyStyle={{ textAlign: "center", padding: `${SPACE["4xl"]} ${SPACE.xl}` }}>
              <div style={{ fontSize: TYPE.body, color: K.muted, marginBottom: SPACE.md }}>{t("noTours")}</div>
              <div style={{ fontSize: TYPE.small, color: K.muted2, marginBottom: space(5) }}>{t("uploadFirst")}</div>
              <Button size="sm" variant="secondary" onClick={() => window.location.href = "/admin/upload"}
                style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
                {t("goToUpload")} <ArrowRight size={12} />
              </Button>
            </Section>
          ) : (
            <Section padded={false} style={{ marginBottom: space(5), overflow: "hidden" }}>
              <DataTable<Tour>
                tableId="s1-rewrite-tours"
                data={paginatedTours}
                getRowId={(row) => row.tour_id}
                onRowClick={(row) => setDetailTour(detailTour?.tour_id === row.tour_id ? null : row)}
                searchable={false}
                paginate={false}
                columns={phoneCardColumns(tourColumns, "name", isPhone)}
              />
              {filteredTours.length > PAGE_SIZE && (
                <div style={{ padding: `${SPACE.md} ${space(5)}`, borderTop: `1px solid ${K.line}`, display: "flex", justifyContent: "flex-end" }}>
                  <Pagination page={page} total={filteredTours.length} pageSize={PAGE_SIZE} onPage={setPage} />
                </div>
              )}
            </Section>
          )}

          {/* The question before a paid run; a removed tour of the selection is not sent */}
          {showConfirm && (
            <StartRunDialog
              choice={{ tourIds: tours.filter(x => selectedIds.has(x.tour_id)).map(x => x.tour_id), seoMode, brandId, brandName }}
              limits={limits}
              onClose={() => setShowConfirm(false)}
              onStarted={(r) => {
                setShowConfirm(false);
                deselectAll();
                toast.success(run("started", r.total));
                void reloadRuns();
              }}
              onTakeOut={(ids) => setSelectedIds(prev => new Set([...prev].filter(id => !ids.includes(id))))}
            >
              {t("confirmLead")}{" "}
              <strong>{t("toursCount", selectedIds.size)}</strong>{" "}
              {t("using")} <strong>{t("seoModeName", seoModeLabel(seoMode))}</strong> {t("modeWith")}{" "}
              <strong>{modelLabel()}</strong>
              {brandName ? t("brandSuffix", brandName) : ""}{t("continueQ")}
            </StartRunDialog>
          )}

          {/* AA-667: live writing panel (steps + streamed tour fields) for one running tour */}
          <Drawer open={liveTour != null} onClose={() => setLiveTour(null)} title={liveTour?.name}>
            {liveTour && (
              <AdminLiveWriter
                jobId={liveTour.jobId}
                active={atWork.has(liveTour.tourId)}
                title={t("title")}
              />
            )}
          </Drawer>

          {/* AA-1307: the imported tours without a rewrite, their trash and restore (its filters read the URL) */}
          <Suspense fallback={null}>
            <ToursReady onRewrite={rewriteFromReady} onChanged={() => void fetchTours()} />
          </Suspense>
        </PageFrameBody>
      </PageFrame>

      {/* Detail panel v2 (handles its own backdrop) */}
      {detailTour && (
        <TourDetailPanelV2
          tourId={detailTour.tour_id}
          tourName={detailTour.src_name}
          rewriteCount={detailTour.rewrite_count}
          onClose={() => setDetailTour(null)}
        />
      )}

      {/* Compare modal */}
      {compareOpen && (
        <CompareModal
          tourIds={[...selectedIds]}
          onClose={() => setCompareOpen(false)}
        />
      )}

    </>
  );
}
