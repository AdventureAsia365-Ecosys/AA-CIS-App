"use client";
// app/admin/overview/_status/Apps.tsx — AA-1140: the four apps (CIS, TripPlanner, Booking, Partner CRM). AA-1300: one
// row per app instead of a tile: overall health (the App health definition), readiness, deployed commit, requests, 5xx
// and p95 of the chosen range coloured by the page's limits (cis.ops.status_*), and the error budget left (the full
// table is on Trends). A signal with no source says "not measured yet", never green. A row (click, Enter)
// opens App health of that app in a drawer (openApp: `appHealth` in the URL).

import { Badge, DataTable, K, useFormat, useIsPhone, useLang, type ColumnDef, type Tone } from "../../../_kit";
import {
  fmtMs, fmtPct, inApps, levelTone, shortSha, type AppTile, type Section, type Traffic, type View,
} from "@/lib/opsStatus";
import { reasonText } from "@/lib/healthReasons";
import { READY_MESSAGES, readyWord } from "@/lib/healthReasons.messages";
import { rowHealth } from "@/lib/opsStatusTabs";
import { APP_STATUS_MESSAGES } from "@/lib/platform.messages";
import type { Slo, SloRow } from "@/lib/opsStatusP2";
import { fmtCount } from "@/lib/numberFormat";
import { BudgetLeft, useP2 } from "./Slo";
import { CompactCard, LevelGlyph, NotMeasured, WhenUp, levelColor, num, small, useST, type ST } from "./ui";
import { useWords } from "./words";

type Row = AppTile & { slo?: SloRow };
/** A number of an app whose traffic is measured, else null (sorts last, shows a dash). */
const measured = (r: Row, pick: (tr: Traffic) => number | null | undefined): number | null =>
  (r.traffic.status === "ok" ? pick(r.traffic) ?? null : null);

function Value({ text, level, sub }: { text: string; level?: string; sub?: string }) {
  return (
    <span style={{ ...num, whiteSpace: "nowrap", color: levelColor(level) }}>
      <LevelGlyph level={level} />{text}{sub && <span style={small}>{` · ${sub}`}</span>}
    </span>
  );
}

/** A health state in the words of the App health drawer ("Healthy", "Needs a look"). */
function useStateWord(): (state: string) => string {
  const t = useST();
  const status = APP_STATUS_MESSAGES[useLang()];
  return (state) => {
    if (state === "no_sample") return t("healthNotSampled");
    return Object.hasOwn(status, state) ? status[state as keyof typeof status] : state.replace(/_/g, " ");
  };
}

/** App health, or the health check when that is worse; the check's own state and time are in the tooltip. */
function HealthCell({ row }: { row: Row }) {
  const t = useST();
  const lang = useLang();
  const words = useStateWord();
  const { formatDateTime } = useFormat();
  const { status, unsampled } = rowHealth(row);
  const check = row.health
    ? [`${t("healthCheck")}: ${words(row.health.state)}, ${formatDateTime(row.health.sampled_at)}`, reasonText(row.health, lang)]
    : [t(row.app === "tripplanner" ? "healthNoCheck" : "healthNoSample")];
  return (
    <span title={[reasonText(row.overall, lang), ...check].filter(Boolean).join(" · ")} style={{ whiteSpace: "nowrap" }}>
      <Badge tone={levelTone(status) as Tone}>{words(status)}</Badge>
      {unsampled && <span style={small}>{` · ${t("healthCheck")}: ${words(unsampled)}`}</span>}
    </span>
  );
}

function RequestsCell({ row: r }: { row: Row }) {
  const lang = useLang();
  if (r.traffic.status !== "ok") {
    const why = r.traffic.status === "not_measured" ? reasonText({ reasons: [{ code: "traffic_not_collected" }] }, lang) : "";
    return <span title={why || undefined}><NotMeasured /></span>;
  }
  return <Value text={fmtCount(r.traffic.requests)} />;
}

function ReadyCell({ status }: { status: string | null }) {
  return <>{readyWord(status, READY_MESSAGES[useLang()])}</>;
}

function columns(t: ST, budgetHeader: string, range: string, warnPct: number, app: (id: string) => string):
  ColumnDef<Row>[] {
  return [
    { id: "app", header: t("colApp"), accessorFn: (r) => app(r.app),
      cell: ({ row }) => <b style={{ color: K.ink }}>{app(row.original.app)}</b> },
    { id: "health", header: t("health"), accessorFn: (r) => rowHealth(r).status, cell: ({ row }) => <HealthCell row={row.original} /> },
    { id: "ready", header: t("ready"), accessorFn: (r) => r.ready ?? "", cell: ({ row }) => <ReadyCell status={row.original.ready} /> },
    { id: "commit", header: t("deployed"), accessorFn: (r) => r.deployed_sha ?? "",
      cell: ({ row }) => <code>{shortSha(row.original.deployed_sha)}</code> },
    { id: "requests", header: t("inRange", t("requests"), range), accessorFn: (r) => measured(r, (x) => x.requests),
      cell: ({ row }) => <RequestsCell row={row.original} /> },
    { id: "errors", header: t("inRange", t("errors5xx"), range), accessorFn: (r) => measured(r, (x) => x.error_rate_pct),
      cell: ({ row, getValue }) => <Value text={fmtPct(getValue() as number | null, 2)} level={row.original.traffic.errors_level}
        sub={row.original.traffic.errors_level === "few" ? t("fewRequests") : undefined} /> },
    { id: "p95", header: t("inRange", t("p95"), range), accessorFn: (r) => measured(r, (x) => x.p95_ms),
      cell: ({ row, getValue }) => <Value text={fmtMs(getValue() as number | null)} level={row.original.traffic.p95_level} /> },
    { id: "budget", header: budgetHeader, accessorFn: (r) => r.slo?.budget_left_pct ?? null,
      cell: ({ row }) => <BudgetLeft row={row.original.slo} warnPct={warnPct} /> },
  ];
}

export function AppsCard({ section, slo, view, openApp }: {
  section: Section<AppTile[]>; slo: Slo | undefined; view: View; openApp: (id: string) => void;
}) {
  const t = useST();
  const p2 = useP2();
  const w = useWords();
  const phone = useIsPhone();
  const range = t(`r${view.range}`);
  // without the objective there is no budget to colour: every cell of that column is then a dash
  const cols = columns(t, p2("colBudget"), range, slo?.rules.budget_warn_pct ?? 0, w.app);
  return (
    <CompactCard title={t("appsTitle")} note={<span style={small}>{t("appsOpen")}</span>} testId="status-apps-card" asOf={section.as_of} refreshS={section.refresh_s}>
      <WhenUp section={section}>
        {(tiles) => (
          <DataTable<Row> tableId="status-apps-table" columns={cols} getRowId={(r) => r.app}
            data={tiles.filter((x) => inApps(x.app, view.apps)).map((x) => ({ ...x, slo: slo?.rows.find((s) => s.app === x.app) }))}
            onRowClick={(r) => openApp(r.app)} rowTestId={(r) => `status-app-${r.app}`} caption={t("appsTitle")} searchable={false} paginate={false} compact
            tableMinWidth={phone ? undefined : 860} />
        )}
      </WhenUp>
    </CompactCard>
  );
}
