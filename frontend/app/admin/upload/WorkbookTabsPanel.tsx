"use client";
// app/admin/upload/WorkbookTabsPanel.tsx — AA-1415: the tabs of an uploaded workbook in the Upload preview. Every tab
// is listed with its kind (the API's classification), header row, tour count, the columns it will not import and its
// tours without an itinerary; the tour tabs can be ticked and the preview read again with exactly those tabs.

import React, { useState } from "react";
import { Badge, Button, Checkbox, DataTable, K, SPACE, TYPE, space, useT } from "../../_kit";
import { WT } from "./WorkbookTabs.messages";

export interface WorkbookTab {
  name: string;
  kind: "template" | "block" | "copy" | "prices" | "suppliers" | "duplicates" | "reference";
  header_row: number | null;
  rows: number;
  tours: number;
  selected: boolean;
  importable: boolean;
  unmatched: string[];
  no_itinerary: { src_name: string; row: number }[];
  no_itinerary_count: number;
  llm_used: boolean;
  note: string | null;
}

const KIND_TONE: Record<WorkbookTab["kind"], "success" | "info" | "warning" | "neutral"> = {
  template: "success", block: "success", copy: "warning", prices: "neutral", suppliers: "neutral",
  duplicates: "info", reference: "neutral",
};

function Heading({ children, tone }: { children: React.ReactNode; tone?: string }) {
  return (
    <div style={{ padding: `${SPACE.sm} ${space(5)} ${SPACE.xs}`, fontSize: TYPE.caption, fontWeight: 700,
      textTransform: "uppercase", letterSpacing: "0.12em", color: tone ?? K.muted }}>
      {children}
    </div>
  );
}

export function WorkbookTabsPanel({ tabs, busy, onApply }: {
  tabs: WorkbookTab[];
  busy: boolean;
  onApply: (tabs: string[]) => void;
}) {
  const t = useT(WT);
  const [chosen, setChosen] = useState<Set<string>>(() => new Set(tabs.filter(x => x.selected).map(x => x.name)));
  const original = tabs.filter(x => x.selected).map(x => x.name).sort().join("\n");
  const changed = [...chosen].sort().join("\n") !== original;
  const toggle = (name: string) => setChosen(prev => {
    const next = new Set(prev);
    if (next.has(name)) next.delete(name); else next.add(name);
    return next;
  });
  const dropped = tabs.filter(x => x.selected).flatMap(x => x.unmatched.map(c => ({ tab: x.name, column: c })));
  const noItin = tabs.filter(x => x.selected).flatMap(x => x.no_itinerary.map(n => ({ tab: x.name, ...n })));
  if (tabs.length === 0) return null;
  return (
    <div>
      <Heading>{t("title")}</Heading>
      <div style={{ padding: `0 ${space(5)} ${SPACE.sm}`, fontSize: TYPE.caption, color: K.muted }}>{t("intro")}</div>
      <div style={{ padding: `0 ${space(5)}` }}>
        <DataTable<WorkbookTab>
          tableId="upload-workbook-tabs"
          data={tabs}
          getRowId={(x) => x.name}
          searchable={false}
          paginate={false}
          compact
          columns={[
            { id: "import", header: t("colImport"), enableSorting: false, cell: ({ row: { original: x } }) => (
              <Checkbox aria-label={x.name} checked={chosen.has(x.name)} disabled={!x.importable || busy}
                onChange={() => toggle(x.name)} />) },
            { id: "tab", header: t("colTab"), enableSorting: false,
              cell: ({ row: { original: x } }) => <span style={{ fontWeight: 600 }}>{x.name}</span> },
            { id: "kind", header: t("colKind"), enableSorting: false, cell: ({ row: { original: x } }) => (
              <Badge tone={KIND_TONE[x.kind] ?? "neutral"}>{t(`kind_${x.kind}` as "kind_template")}</Badge>) },
            { id: "header", header: t("colHeader"), enableSorting: false,
              cell: ({ row: { original: x } }) => x.header_row ?? t("noHeader") },
            { id: "tours", header: t("colTours"), enableSorting: false, cell: ({ row: { original: x } }) => x.tours },
            { id: "unmatched", header: t("colNotImported"), enableSorting: false,
              cell: ({ row: { original: x } }) => (
                <span style={{ fontSize: TYPE.caption, color: x.unmatched.length ? K.amberDeep : K.muted }}>
                  {x.unmatched.length ? x.unmatched.join(", ") : t("none")}
                </span>) },
            { id: "noitin", header: t("colNoItinerary"), enableSorting: false,
              cell: ({ row: { original: x } }) => x.no_itinerary_count || t("none") },
          ]}
        />
      </div>
      <div style={{ padding: `${SPACE.sm} ${space(5)}`, display: "flex", gap: SPACE.sm, alignItems: "center" }}>
        <Button size="sm" disabled={!changed || busy || chosen.size === 0} onClick={() => onApply([...chosen])}>
          {busy ? t("applying") : t("applyTabs")}
        </Button>
        {chosen.size === 0 && <span style={{ fontSize: TYPE.caption, color: K.danger }}>{t("selectAtLeastOne")}</span>}
      </div>
      {dropped.length > 0 && (
        <div>
          <Heading tone={K.amberDeep}>{t("droppedTitle", dropped.length)}</Heading>
          <div style={{ padding: `0 ${space(5)} ${SPACE.sm}`, fontSize: TYPE.caption, color: K.muted }}>
            {t("droppedIntro")}
            <ul style={{ margin: `${SPACE.xs} 0 0`, paddingLeft: space(5) }}>
              {dropped.map((d, i) => <li key={i}><b>{d.column}</b> · {d.tab}</li>)}
            </ul>
          </div>
        </div>
      )}
      {noItin.length > 0 && (
        <div>
          <Heading tone={K.danger}>{t("noItineraryTitle", noItin.length)}</Heading>
          <div style={{ padding: `0 ${space(5)} ${SPACE.sm}`, fontSize: TYPE.caption, color: K.muted }}>
            {t("noItineraryIntro")}
            <ul style={{ margin: `${SPACE.xs} 0 0`, paddingLeft: space(5) }}>
              {noItin.map((n, i) => <li key={i}><b>{n.src_name}</b> · {n.tab}, {t("rowN", n.row)}</li>)}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}
