"use client";
// app/admin/platform/alerts/AlertsTable.tsx — AA-1311: every alert condition, one line per row and six columns (State
// first, so no width cuts it off); the rest of a row is in its details (AlertDetails.tsx). The counted chips, the search
// and the filters are in the URL; a chip's count is the number of rows it leaves in the table.
import { useMemo, type CSSProperties } from "react";
import {
  DataTable, FilterBar, K, SPACE, SegmentedControl, TYPE, mono, sans, useT, useUrlFilters, type ColumnDef,
} from "../../../_kit";
import {
  QUICK, TYPES, appOptions, matchesRow, meaning, quickChange, quickCount, quickOf, type CatalogueRow, type Quick,
} from "@/lib/alertsCatalogue";
import { CATALOGUE } from "./catalogue.messages";
import { SeverityBadge, StateBadge } from "./parts";

const FILTER_KEYS = ["q", "app", "type", "severity", "state", "edit", "gaps"] as const;

function cut(maxWidth: number, extra: CSSProperties = {}): CSSProperties {
  return {
    display: "block", maxWidth, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontSize: TYPE.small,
    ...extra,
  };
}

function useColumns(): ColumnDef<CatalogueRow, unknown>[] {
  const t = useT(CATALOGUE);
  return useMemo(() => [
    { id: "alert", header: t("colAlert"), accessorFn: (r) => r.name, meta: { priority: 1 },
      cell: ({ row: { original: r } }) => (
        <span title={r.name} style={cut(270, { fontFamily: mono, fontSize: TYPE.caption, color: K.ink })}>{r.name}</span>
      ) },
    { id: "state", header: t("colState"), accessorFn: (r) => r.state ?? "", meta: { priority: 1 },
      cell: ({ row: { original: r } }) => <StateBadge state={r.state} /> },
    { id: "meaning", header: t("colMeaning"), accessorFn: (r) => meaning(r), meta: { priority: 3 },
      cell: ({ row: { original: r } }) => <span title={meaning(r)} style={cut(330, { color: K.body })}>{meaning(r)}</span> },
    { id: "severity", header: t("colSeverity"), accessorFn: (r) => r.severity ?? "untagged", meta: { priority: 2 },
      cell: ({ row: { original: r } }) => <span style={{ whiteSpace: "nowrap" }}><SeverityBadge severity={r.severity} /></span> },
    { id: "app", header: t("colApp"), accessorFn: (r) => r.app_label,
      cell: ({ row: { original: r } }) => <span style={cut(120)}>{r.app_label}</span> },
    { id: "threshold", header: t("colThreshold"), accessorFn: (r) => r.threshold ?? "",
      cell: ({ row: { original: r } }) => <span title={r.threshold ?? undefined} style={cut(130)}>{r.threshold ?? "—"}</span> },
  ], [t]);
}

function QuickChips({ rows }: { rows: CatalogueRow[] }) {
  const t = useT(CATALOGUE);
  const { get, setMany } = useUrlFilters();
  return (
    <SegmentedControl<Quick> label={t("quickLabel")} appearance="chips" size="sm" testId="alerts-quick"
      value={quickOf({ state: get("state"), severity: get("severity"), gaps: get("gaps") })}
      onChange={(k) => setMany(quickChange(k))}
      options={QUICK.map((k) => ({ value: k, label: t(`quick_${k}` as "quick_all"), count: quickCount(rows, k) }))} />
  );
}

function Filters({ rows }: { rows: CatalogueRow[] }) {
  const t = useT(CATALOGUE);
  const types = TYPES.map((k) => ({ k, n: rows.filter((r) => r.type === k).length })).filter(({ n }) => n > 0);
  return (
    <FilterBar testId="alerts-catalogue-filters" search={{ placeholder: t("search") }} selects={[
      { key: "app", label: t("app"), allLabel: t("allApps"), options: appOptions(rows), width: 170 },
      { key: "type", label: t("type"), allLabel: t("allTypes"),
        options: types.map(({ k, n }) => ({ value: k, label: `${t(`type_${k}` as "type_metric")} (${n})` })), width: 170 },
      { key: "severity", label: t("severity"), allLabel: t("allSeverities"), options: [
        { value: "page", label: t("sev_page") }, { value: "ticket", label: t("sev_ticket") },
        { value: "untagged", label: t("sev_untagged") }], width: 140 },
      { key: "state", label: t("state"), allLabel: t("anyState"), options: [
        { value: "firing", label: t("stateFiring") }, { value: "quiet", label: t("stateQuiet") }], width: 130 },
      { key: "edit", label: t("edit"), allLabel: t("anyEdit"), options: [
        { value: "settings", label: t("edit_settings") }, { value: "terraform", label: t("edit_terraform") },
        { value: "none", label: t("edit_none") }], width: 140 },
    ]} extraKeys={["gaps"]} extraChips={[{ key: "gaps", label: t("gapFilter"), valueLabel: () => t("gapsOnly") }]} />
  );
}

export default function AlertsTable({ rows, onOpen }: { rows: CatalogueRow[]; onOpen: (id: string) => void }) {
  const t = useT(CATALOGUE);
  const { get, setMany } = useUrlFilters();
  const columns = useColumns();
  const filter = {
    q: get("q"), app: get("app"), type: get("type"), severity: get("severity"), state: get("state"), edit: get("edit"),
    gaps: get("gaps"),
  };
  const shown = rows.filter((r) => matchesRow(r, filter));
  return (
    <section aria-labelledby="alerts-all-title" style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.md }}>
      <h2 id="alerts-all-title" style={{ margin: 0, fontSize: TYPE.h3, fontWeight: 600, color: K.ink, fontFamily: sans }}>
        {t("allTitle")}</h2>
      <QuickChips rows={rows} />
      <Filters rows={rows} />
      <DataTable<CatalogueRow> tableId="alerts-on-call" caption={t("allTitle")} data={shown} columns={columns}
        getRowId={(r) => r.id} rowTestId={(r) => `alerts-row-${r.id}`} searchable={false} compact
        filtered={Object.values(filter).some(Boolean)} emptyTitle={t("noRows")} noMatchTitle={t("noRows")}
        onClearFilters={() => setMany(Object.fromEntries(FILTER_KEYS.map((k) => [k, null])))}
        onRowClick={(r) => onOpen(r.id)} tableMinWidth={980} enableCsv csvFilename="alerts-catalogue.csv" />
    </section>
  );
}
