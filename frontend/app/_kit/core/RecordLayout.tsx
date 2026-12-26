// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/RecordLayout.tsx
// S300 UI audit P2-13 / L3: the one frame of a record page (a supplier, a trip, a tenant): the facts on the left, the tabs
// and the open tab in the middle, people / tasks / tags on the right. Built from kit parts: the caller passes a
// PageHeader, Sections and FactLists; the strip is the kit Tabs (underline, or links for tabs that are routes).
//
//   <RecordLayout
//     header={<PageHeader title={s.name} back={{ href: "/suppliers", label: "Suppliers" }} />}
//     factsSummary={[{ label: "Country", value: s.country }, { label: "Phone", value: s.phone }]}
//     facts={<Section title="Contact"><FactList layout="rows">…</FactList></Section>}
//     tabs={{ tabs: TABS, active: tab, onChange: setTab, urlParam: "tab", ariaLabel: "Supplier sections" }}
//     side={<RecentActivity />}
//   >{the open tab}</RecordLayout>
//
// Columns (CSS only, so the server HTML is right at every width; no container query, which would make the layout the
// containing block of the position: fixed menus and drawers inside a tab):
//   window            normal                                   `wideTab` (the open tab is a wide table)
//   from 1440 px      facts | tab | side                       facts, side under them | tab
//   from 1024 px      facts, side under them | tab             one column
//   below             one column                               one column
// One column = header, a short strip of the summary facts with "Show all facts", tabs, tab, side: the record's
// content starts on the first screen of a phone.

import { useId, useState, type ReactNode } from "react";
import { LinkButton } from "./Buttons";
import { Fact, FactList } from "./FactList";
import { RECORD_MESSAGES } from "./record.messages";
import { Tabs, type TabItem, type TabsProps } from "./Tabs";
import { COLUMN_BREAKPOINTS, K, NEG_HAIRLINE, RADIUS, sans, SPACE, space } from "./tokens";
import { useT } from "./useI18n";

const SIDE_COLUMN = "256px";
const ROOT = ".aa-kit-record";

/** Two columns: the facts, and the side under them, beside the tab. */
const twoColumns = (root: string) =>
  `${root}{grid-template-columns:${SIDE_COLUMN} minmax(0,1fr);grid-template-rows:auto 1fr}` +
  `${root}>.aa-kit-record__main{grid-column:2;grid-row:1/span 2}` +
  `${root}>.aa-kit-record__side{grid-column:1;grid-row:2}` +
  `${root} .aa-kit-record__strip{display:none}` +
  `${root} .aa-kit-record__facts{display:flex}`;

const RECORD_CSS =
  `${ROOT}{display:grid;gap:${space(5)};grid-template-columns:minmax(0,1fr);align-items:start;font-family:${sans}}` +
  `${ROOT}>*{min-width:0}` +
  `.aa-kit-record__facts,.aa-kit-record__side{display:flex;flex-direction:column;gap:${space(5)}}` +
  `.aa-kit-record__facts:not([data-open]){display:none}` +
  `@media (min-width: ${COLUMN_BREAKPOINTS.two}px){${twoColumns(`${ROOT}:not([data-wide-tab])`)}}` +
  `@media (min-width: ${COLUMN_BREAKPOINTS.three}px){${twoColumns(`${ROOT}[data-wide-tab]`)}` +
  `${ROOT}[data-side]:not([data-wide-tab]){grid-template-columns:${SIDE_COLUMN} minmax(0,1fr) ${SIDE_COLUMN};grid-template-rows:auto}` +
  `${ROOT}[data-side]:not([data-wide-tab])>.aa-kit-record__main{grid-row:1}` +
  `${ROOT}[data-side]:not([data-wide-tab])>.aa-kit-record__side{grid-column:3;grid-row:1}}`;

export type RecordFact = { label: string; value: ReactNode };

/** The kit Tabs of a record: "underline" (default) or "links" (each tab is a route). */
export type RecordTabs = Omit<TabsProps, "variant" | "style" | "className"> & { variant?: "underline" | "links" };

export type RecordLayoutProps = {
  /** The PageHeader (name, way back, actions). */
  header?: ReactNode;
  /** Full width between the header and the columns: a readiness strip, a Callout. */
  band?: ReactNode;
  /** The facts column: Sections with a FactList, or one card. */
  facts: ReactNode;
  /** The two to four facts that stay on screen when the facts are folded (one column). */
  factsSummary?: readonly RecordFact[];
  factsLabel?: string;
  tabs?: RecordTabs;
  /** People, tasks, tags, recent activity. */
  side?: ReactNode;
  sideLabel?: string;
  /** The open tab holds a wide table: give it the side column's room too. */
  wideTab?: boolean;
  /** The open tab. */
  children: ReactNode;
  testId?: string;
};

/** The facts column, and the strip that stands in for it in one column. */
function RecordFacts({ facts, summary, label }: { facts: ReactNode; summary: readonly RecordFact[]; label?: string }) {
  const t = useT(RECORD_MESSAGES);
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <section aria-label={label ?? t("facts")} data-kit-record-part="facts">
      <div
        className="aa-kit-record__strip"
        style={{ padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: RADIUS.md, border: `1px solid ${K.line}`, background: K.card, marginBottom: open ? SPACE.md : 0 }}
      >
        {summary.length > 0 && (
          <FactList layout="inline">
            {summary.map((f) => <Fact key={f.label} label={f.label}>{f.value}</Fact>)}
          </FactList>
        )}
        <LinkButton onClick={() => setOpen(!open)} aria-expanded={open} aria-controls={id} style={{ minHeight: 24 }}>
          {t(open ? "hideFacts" : "showFacts")}
        </LinkButton>
      </div>
      <div id={id} className="aa-kit-record__facts" data-open={open ? "" : undefined}>{facts}</div>
    </section>
  );
}

/** The open tab's name for its panel (plain text labels only). */
function activeLabel(tabs: readonly TabItem[], active: string): string | undefined {
  const label = tabs.find((x) => x.key === active)?.label;
  return typeof label === "string" ? label : undefined;
}

function RecordTabPanel({ tabs, children }: { tabs: RecordTabs; children: ReactNode }) {
  const links = tabs.variant === "links";
  return (
    <>
      <div style={{ borderBottom: `1px solid ${K.line}`, marginBottom: space(5) }}>
        <Tabs {...tabs} variant={tabs.variant ?? "underline"} style={{ marginBottom: NEG_HAIRLINE }} />
      </div>
      {links ? children : <div role="tabpanel" aria-label={activeLabel(tabs.tabs, tabs.active) ?? tabs.ariaLabel}>{children}</div>}
    </>
  );
}

const present = (on: boolean) => (on ? "" : undefined);

export function RecordLayout({
  header, band, facts, factsSummary = [], factsLabel, tabs, side, sideLabel, wideTab = false, children, testId,
}: RecordLayoutProps) {
  const t = useT(RECORD_MESSAGES);
  const hasSide = side != null;
  return (
    <div data-testid={testId} data-kit-record="" style={{ minWidth: 0 }}>
      <style href="aa-kit-record" precedence="default">{RECORD_CSS}</style>
      {header}
      {band != null && <div style={{ marginBottom: space(5), minWidth: 0 }}>{band}</div>}
      <div className="aa-kit-record" data-side={present(hasSide)} data-wide-tab={present(wideTab)}>
        <RecordFacts facts={facts} summary={factsSummary} label={factsLabel} />
        <div className="aa-kit-record__main">{tabs ? <RecordTabPanel tabs={tabs}>{children}</RecordTabPanel> : children}</div>
        {hasSide && (
          <section aria-label={sideLabel ?? t("side")} className="aa-kit-record__side" data-kit-record-part="side">{side}</section>
        )}
      </div>
    </div>
  );
}
