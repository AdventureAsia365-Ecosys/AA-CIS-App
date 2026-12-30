"use client";
// app/admin/upload/WorkbookTabsPanel.tsx — AA-1415: the tabs of an uploaded workbook in the Upload preview. Every tab
// is listed with its kind (the API's classification), header row, tour count, the columns it will not import and its
// tours without an itinerary; the tour tabs can be ticked and the preview read again with exactly those tabs.

import React, { useState } from "react";
import { Badge, Button, Checkbox, DataTable, K, SPACE, TYPE, space, useT } from "../../_kit";
import type { MatchPair } from "./reviewRows";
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

/** The parts of an Upload file row this panel reads and writes (page.tsx FileState). */
interface PanelFile<R> {
  id: string;
  status: string;
  s3Key?: string;
  tabs?: string[];
  matches?: MatchPair[];
  parseResult?: R;
}
type PanelUpdate<R> = { parseResult?: R; tabs?: string[]; status?: "parsed" | "blocked-file" | "error"; parseError?: string };

/** Every tab of a parsed file (nothing for a file that is not read or a response without tabs). Ticking tour tabs and
 * "Preview with these tabs" reads the uploaded file again with exactly those tabs; Commit sends the same list. */
export function WorkbookTabsPanel<R extends { status: string; tabs?: WorkbookTab[] }>({ file, tenantId, onUpdate, onFailed }: {
  file: PanelFile<R>;
  tenantId: string;
  onUpdate: (id: string, update: PanelUpdate<R>) => void;
  /** After a refused preview: the limits may have changed, so the page reads them again. */
  onFailed: () => void;
}) {
  // AA-1488: also when these tabs were imported before, so the other tabs of the workbook can be chosen.
  const tabs = file.status === "parsed" || file.status === "blocked-file" ? file.parseResult?.tabs ?? [] : [];
  return tabs.length === 0 ? null : (
    <TabsBody key={(file.tabs ?? []).join("\n")} tabs={tabs} onApply={async (chosen, setBusy) => {
      setBusy(true);
      try {
        const res = await fetch("/api/admin/ingest-s3", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ s3_key: file.s3Key, tenant_id: tenantId, dry_run: true, tabs: chosen, matches: file.matches }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `HTTP ${res.status}`);
        onUpdate(file.id, { parseResult: data as R, tabs: chosen, status: data.status === "blocked" ? "blocked-file" : "parsed" });
      } catch (err) {
        onUpdate(file.id, { status: "error", parseError: err instanceof Error ? err.message : String(err) });
        onFailed();
      } finally {
        setBusy(false);
      }
    }} />
  );
}

function TabsBody({ tabs, onApply }: {
  tabs: WorkbookTab[];
  onApply: (tabs: string[], setBusy: (b: boolean) => void) => void;
}) {
  const t = useT(WT);
  const [busy, setBusy] = useState(false);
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
        <Button size="sm" disabled={!changed || busy || chosen.size === 0} onClick={() => onApply([...chosen], setBusy)}>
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
