"use client";
// app/admin/seo-intelligence/page.tsx
// AA-705 — SEO Intelligence: 4 tabs (Overview / Keywords / Questions / Gaps) merging
// search_demand + seo_context + published_tours. UI kit + react-query (AA-662).
// AA-1039 R6 rest (IA §6.2): the Spend tab (DataForSEO cost by endpoint) folded into Spend › DataForSEO, which shows
// the same dfs_call_log rollup with the balance, the runs by job and the markets; a link there replaces it for the
// roles that may open Spend (`?tab=spend` answers 307 there, lib/adminIa.ts).
// Data: GET /api/admin/seo-intelligence (BFF -> /admin/seo-intelligence).
// AA-994: text in the UI language (messages.ts); keywords, questions and markets from the API stay as sent.
// AA-1122: the Research tab (ResearchTab.tsx): automatic research, the month cap, what waits, the last runs, Preview /
// Run; `?tab=research` opens it (the research alerts link there).

import type { ColumnDef } from "@tanstack/react-table";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { Wallet } from "lucide-react";
import {
  apiGet,
  Badge,
  DataTable,
  EmptyState,
  ErrorState,
  K,
  LoadingScreen,
  PageHeader,
  SkeletonStyle,
  Tabs, PageFrame, Checkbox,
  useT,
  type Translator,
  useAdminIdentity, SPACE, TYPE, space,
} from "../../_kit";
import { canSeePage } from "@/lib/rbac";
import { SEO } from "./messages";
import { RESEARCH } from "./research.messages";
import { ResearchTab } from "./ResearchTab";

type T = Translator<typeof SEO.en>;

/** Spend › AI & data spend › DataForSEO: cost by endpoint and tenant, balance, runs by job, markets. */
const DFS_SPEND_HREF = "/admin/spend?tab=spend&view=dfs";

interface DemandRow {
  market: string;
  keywords: number;
  keywords_with_volume: number;
  total_volume: number;
  linked_keywords?: number;   // AA-1127: keywords our tours use (published_tours.seo_keywords_used)
  linked_volume?: number;
}
interface KeywordRow {
  keyword: string;
  market: string;
  search_volume: number;
  tours_using: number;
  used_in_content: boolean;
}
interface GapRow {
  tour_id: string;
  name: string;
  country: string;
  has_research: boolean;
}
interface SeoData {
  overview: {
    total_tours: number;
    seo_covered: number;
    coverage_pct: number;
    tours_with_volume: number;
    with_volume_pct: number;
    paa_total: number;
    demand_by_market: DemandRow[];
    freshness: {
      places_researched: number;
      places_expired: number;
      median_age_days: number | null;
      fresh_days: number;
      last_researched: string | null;
    };
  };
  keywords: KeywordRow[];
  questions: { question: string; markets: string[] }[];
  gaps: GapRow[];
}

const TABS = [
  { key: "overview", label: "tabOverview" },
  { key: "keywords", label: "tabKeywords" },
  { key: "questions", label: "tabQuestions" },
  { key: "gaps", label: "tabGaps" },
] as const;
const RESEARCH_TAB = "research";
// AA-1127 C3 (S283 UI audit): every tab is a deep link (?tab=keywords|questions|gaps|research), like the other admin
// pages; the Overview tab is the bare URL.
const TAB_KEYS: readonly string[] = [...TABS.map((x) => x.key), RESEARCH_TAB];
function seoTabFromParam(wanted: string | null): string {
  return wanted && TAB_KEYS.includes(wanted) ? wanted : "overview";
}

function Stat({ label, value, sub, color = K.ink }: {
  label: string; value: React.ReactNode; sub?: string; color?: string;
}) {
  return (
    <div style={{ background: K.bg, border: `1px solid ${K.line}`, borderRadius: 10, padding: `${SPACE.md} ${SPACE.md}` }}>
      <div style={{ fontSize: TYPE.caption, fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: K.muted2 }}>
        {label}
      </div>
      <div style={{ fontSize: TYPE.h1, fontWeight: 600, color, fontVariantNumeric: "tabular-nums", marginTop: SPACE["2xs"] }}>
        {value}
      </div>
      {sub && <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"] }}>{sub}</div>}
    </div>
  );
}

function OverviewTab({ d }: { d: SeoData["overview"] }) {
  const t = useT(SEO);
  // AA-1127 (C1): the bar shows the demand our tours use; the raw total (generic terms included) stays as a column
  const maxVol = Math.max(1, ...d.demand_by_market.map((m) => m.linked_volume ?? m.total_volume));
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg }}>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: SPACE.md }}>
        <Stat label={t("seoCoverage")} value={`${d.coverage_pct}%`} sub={t("masters", d.seo_covered, d.total_tours)} color={K.accentDeep} />
        <Stat label={t("withVolume")} value={`${d.with_volume_pct}%`} sub={t("mastersCount", d.tours_with_volume)} color={K.success} />
        <Stat label={t("paaQuestions")} value={d.paa_total.toLocaleString()} />
        <Stat label={t("placesResearched")} value={d.freshness.places_researched.toLocaleString()}
          sub={d.freshness.places_expired > 0 ? t("expired", d.freshness.places_expired, d.freshness.fresh_days) : t("allFresh")}
          color={d.freshness.places_expired > 0 ? K.amber : K.ink} />
        <Stat label={t("medianAge")} value={d.freshness.median_age_days != null ? t("days", d.freshness.median_age_days) : "—"} />
      </div>
      <div style={{ background: K.card, border: `1px solid ${K.line}`, borderRadius: 12, padding: `${SPACE.lg} ${SPACE.lg}` }}>
        <div style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink, marginBottom: SPACE.md }}>{t("demandByMarket")}</div>
        <DataTable<DemandRow>
          tableId="seo-demand-by-market"
          data={d.demand_by_market}
          getRowId={(m) => m.market}
          searchable={false}
          paginate={false}
          compact
          emptyTitle={t("noDemand")}
          columns={[
            { id: "market", header: t("market"), accessorKey: "market",
              cell: ({ row }) => <span style={{ fontWeight: 600, color: K.ink }}>{row.original.market}</span> },
            { id: "keywords", header: t("keywords"), accessorKey: "keywords", meta: { align: "right" },
              cell: ({ row }) => row.original.keywords.toLocaleString() },
            { id: "withVolume", header: t("withVolumeCol"), accessorKey: "keywords_with_volume", meta: { align: "right" },
              cell: ({ row }) => row.original.keywords_with_volume.toLocaleString() },
            { id: "totalVolume", header: t("totalVolume"), accessorKey: "total_volume", meta: { align: "right" },
              cell: ({ row }) => <span style={{ fontVariantNumeric: "tabular-nums" }}>{row.original.total_volume.toLocaleString()}</span> },
            { id: "linkedVolume", header: t("linkedVolume"), accessorFn: (m) => m.linked_volume ?? 0, meta: { align: "right" },
              cell: ({ row }) => <span style={{ fontVariantNumeric: "tabular-nums" }}>{(row.original.linked_volume ?? 0).toLocaleString()}</span> },
            { id: "bar", header: "", enableSorting: false, meta: { hideLabelOnCard: true }, cell: ({ row }) => (
              <div style={{ minWidth: 120, height: 8, background: K.line2, borderRadius: 4, overflow: "hidden" }}>
                <div style={{ width: `${((row.original.linked_volume ?? row.original.total_volume) / maxVol) * 100}%`, height: "100%", background: K.accent }} />
              </div>
            ) },
          ]}
        />
      </div>
    </div>
  );
}

/** AA-1127 (C1): the Keywords rows shown: only the ones our tours use when the box is ticked (the default). */
function shownKeywords(rows: KeywordRow[], linkedOnly: boolean): KeywordRow[] {
  return linkedOnly ? rows.filter((r) => r.used_in_content) : rows;
}

const kwColumns = (t: T): ColumnDef<KeywordRow, unknown>[] => [
  { accessorKey: "keyword", header: t("keyword") },
  { accessorKey: "market", header: t("market"), cell: (c) => <Badge tone="neutral" dot={false}>{String(c.getValue())}</Badge> },
  {
    accessorKey: "search_volume", header: t("volumeMo"),
    cell: (c) => <span style={{ fontVariantNumeric: "tabular-nums" }}>{Number(c.getValue()).toLocaleString()}</span>,
  },
  { accessorKey: "tours_using", header: t("toursUsing") },
  {
    accessorKey: "used_in_content", header: t("inContent"),
    cell: (c) => (c.getValue() ? <Badge tone="success" dot={false}>{t("yes")}</Badge> : <span style={{ color: K.muted2 }}>{t("no")}</span>),
  },
];

function GapsTab({ gaps }: { gaps: GapRow[] }) {
  const t = useT(SEO);
  if (gaps.length === 0) {
    return <EmptyState title={t("noGapsTitle")} description={t("noGapsBody")} />;
  }
  const byCountry: Record<string, GapRow[]> = {};
  for (const g of gaps) (byCountry[g.country || t("unknownCountry")] ??= []).push(g);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
      <div style={{ fontSize: TYPE.caption, color: K.muted }}>
        {t("gapsIntro", gaps.length)}
      </div>
      {Object.entries(byCountry).map(([country, rows]) => (
        <div key={country} style={{ background: K.card, border: `1px solid ${K.line}`, borderRadius: 12, padding: `${SPACE.md} ${SPACE.lg}` }}>
          <div style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink, marginBottom: SPACE.sm }}>
            {country} <span style={{ color: K.muted2, fontWeight: 400 }}>· {rows.length}</span>
          </div>
          <DataTable<GapRow>
            tableId="seo-gaps"
            data={rows}
            getRowId={(g) => g.tour_id}
            searchable={false}
            paginate={false}
            compact
            columns={[
              { id: "tour", header: t("tour"), accessorKey: "name", cell: ({ row }) => (
                <a href={`/admin/master-content?tour=${row.original.tour_id}`} style={{ color: K.accentDeep, textDecoration: "none" }}>
                  {row.original.name}
                </a>
              ) },
              { id: "state", header: t("researchState"), accessorKey: "has_research", meta: { align: "right" }, cell: ({ row }) => (
                row.original.has_research
                  ? <Badge tone="warning" dot={false}>{t("researchedNoVolume")}</Badge>
                  : <Badge tone="danger" dot={false}>{t("neverResearched")}</Badge>
              ) },
            ]}
          />
        </div>
      ))}
    </div>
  );
}

export default function SeoIntelligenceRoute() {
  // AA-1122: useSearchParams() (the research alerts link to ?tab=research) needs a Suspense boundary.
  return (
    <Suspense fallback={null}>
      <SeoIntelligencePage />
    </Suspense>
  );
}

/** AA-1039 R6 rest: DataForSEO spend lives on Spend (AI & spend roles); content_lead, who also reads this page, has no
 *  spend.read (root audit S265 §4.1), so the link shows only to a role that may open Spend. */
function DfsSpendLink() {
  const t = useT(SEO);
  if (!canSeePage(useAdminIdentity().role, "/admin/spend")) return null;
  return (
    <Link href={DFS_SPEND_HREF} data-testid="seo-dfs-spend-link"
      style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.small, fontWeight: 600, color: K.accentDeep }}>
      <Wallet size={14} /> {t("dfsSpendLink")}
    </Link>
  );
}

function SeoIntelligencePage() {
  const t = useT(SEO);
  const tr = useT(RESEARCH);
  const kwCols = useMemo(() => kwColumns(t), [t]);
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [tab, setTabState] = useState(() => seoTabFromParam(params.get("tab")));
  const setTab = (key: string) => {
    setTabState(key);
    const next = new URLSearchParams(params.toString());
    if (key === "overview") next.delete("tab");
    else next.set("tab", key);
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  };
  // AA-1127 (C1): the Keywords tab opens on the keywords our tours use (the API lists them first)
  const [linkedOnly, setLinkedOnly] = useState(true);
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["admin-seo-intelligence"],
    queryFn: () => apiGet<SeoData>("/api/admin/seo-intelligence", { admin: true }),
  });

  return (
    <>
      <SkeletonStyle />
      <PageFrame>
          <PageHeader
            title={t("title")}
            description={t("description")}
            actions={<DfsSpendLink />}
          />
          <div style={{ marginBottom: space(5) }}>
            <Tabs tabs={[...TABS.map((x) => ({ key: x.key, label: t(x.label) })),
              { key: RESEARCH_TAB, label: tr("tabResearch") }]} active={tab} onChange={setTab} />
          </div>

          {tab === RESEARCH_TAB ? (
            <ResearchTab />
          ) : isLoading ? (
            <LoadingScreen message={t("loading")} />
          ) : isError ? (
            <ErrorState message={(error as Error)?.message || t("loadFailed")} onRetry={() => refetch()} />
          ) : !data ? null : (
            <>
              {tab === "overview" && <OverviewTab d={data.overview} />}
              {tab === "keywords" && (
                <>
                <label style={{ display: "inline-flex", gap: SPACE.xs, alignItems: "center", fontSize: TYPE.small, color: K.ink3, marginBottom: SPACE.sm }}>
                  <Checkbox checked={linkedOnly} onChange={(e) => setLinkedOnly(e.target.checked)} />
                  {t("linkedOnly")}
                </label>
                <DataTable<KeywordRow>
                  tableId="seo-keywords"
                  data={shownKeywords(data.keywords, linkedOnly)}
                  columns={kwCols}
                  getRowId={(r) => `${r.keyword}:${r.market}`}
                  searchable
                  searchPlaceholder={t("searchKeywords")}
                  pageSize={25}
                />
                </>
              )}
              {tab === "questions" && (
                data.questions.length === 0 ? (
                  <EmptyState title={t("noPaaTitle")} description={t("noPaaBody")} />
                ) : (
                  <div style={{ background: K.card, border: `1px solid ${K.line}`, borderRadius: 12, padding: `${SPACE.sm} ${SPACE.xs}` }}>
                    {data.questions.map((q, i) => (
                      <div key={i} style={{
                        display: "flex", justifyContent: "space-between", alignItems: "center", gap: SPACE.md,
                        padding: `${SPACE.sm} ${SPACE.md}`, borderBottom: i < data.questions.length - 1 ? `1px solid ${K.line2}` : "none",
                      }}>
                        <span style={{ fontSize: TYPE.small, color: K.body }}>{q.question}</span>
                        <span style={{ display: "flex", gap: SPACE.xs, flexShrink: 0 }}>
                          {q.markets.map((m) => <Badge key={m} tone="neutral" dot={false}>{m}</Badge>)}
                        </span>
                      </div>
                    ))}
                  </div>
                )
              )}
              {tab === "gaps" && <GapsTab gaps={data.gaps} />}
            </>
          )}
        </PageFrame>
    </>
  );
}
