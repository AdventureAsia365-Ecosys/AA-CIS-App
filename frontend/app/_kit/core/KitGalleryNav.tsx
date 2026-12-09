// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitGalleryNav.tsx
// The kit gallery entries of the navigation and notice patterns (S300 UI audit P2-04 / P2-06), kept apart from
// KitGallery.tsx (its size budget): Tabs v2 (the "More" overflow on the track and the underline strip, the links
// variant), Callout (every tone, a title with an action, a dismissable error), PageHeader v2 (the title from the app's
// IA through PageIaProvider, the `back` link of a detail page) and PageNotFound. KitGallery passes its Entry frame in,
// so the entries look and are captured like every other (`data-kit-gallery`). The open "More" list is the state
// `tabs-more-open` (tests/e2e/visual/kit-pixels.spec.ts). No URL param here: the gallery's address stays as it is.

import { useState, type ReactNode } from "react";
import { Button } from "./Buttons";
import { Callout } from "./Callout";
import { GALLERY_NAV_MESSAGES } from "./kitGalleryNav.messages";
import { PageIaProvider } from "./PageHeaderParts";
import { PageNotFound } from "./PageNotFound";
import { PageHeader } from "./primitives";
import { Tabs } from "./Tabs";
import { K, TYPE, RADIUS, SPACE } from "./tokens";
import { useT } from "./useI18n";

type EntryFrame = (p: { id: string; title: string; children: ReactNode }) => ReactNode;

function Labelled({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
      <span style={{ fontSize: TYPE.small, color: K.muted }}>{label}</span>
      {children}
    </div>
  );
}

const TAB_KEYS = ["overview", "coverage", "validity", "lines", "merges", "history", "settings"] as const;
const TAB_LABEL = {
  overview: "tabOverview", coverage: "tabCoverage", validity: "tabValidity", lines: "tabLines", merges: "tabMerges",
  history: "tabHistory", settings: "tabSettings",
} as const;

function TabsDemo() {
  const t = useT(GALLERY_NAV_MESSAGES);
  const [track, setTrack] = useState("coverage");
  const [line, setLine] = useState("settings");
  const tabs = TAB_KEYS.map((k) => ({ key: k, label: t(TAB_LABEL[k]) }));
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
      <Labelled label={t("tabsTrack")}>
        <div data-kit-gallery-state="tabs-more-open" style={{ minWidth: 0 }}>
          <Tabs tabs={tabs} active={track} onChange={setTrack} overflowAfter={4} ariaLabel={t("tabsSections")} />
        </div>
      </Labelled>
      <Labelled label={t("tabsUnderline")}>
        <Tabs variant="underline" tabs={tabs.map((x, i) => (i === 1 ? { ...x, count: 12 } : x))} active={line}
          onChange={setLine} overflowAfter={5} ariaLabel={t("tabsSections")} />
      </Labelled>
      <Labelled label={t("tabsLinks")}>
        <Tabs variant="links" ariaLabel={t("tabsPages")} active="coverage"
          tabs={tabs.slice(0, 4).map((x) => ({ ...x, href: `#kit-gallery-${x.key}` }))} />
      </Labelled>
    </div>
  );
}

function CalloutDemo() {
  const t = useT(GALLERY_NAV_MESSAGES);
  const [shown, setShown] = useState(true);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, maxWidth: 720 }}>
      <Callout testId="kit-gallery-callout-info">{t("calloutInfo")}</Callout>
      <Callout tone="success" role="status" testId="kit-gallery-callout-success">{t("calloutSuccess")}</Callout>
      <Callout tone="warning" title={t("calloutWarningTitle")} testId="kit-gallery-callout-warning"
        actions={<Button size="sm" variant="secondary">{t("calloutAction")}</Button>}>
        {t("calloutWarning")}
      </Callout>
      {shown && (
        <Callout tone="danger" role="alert" onDismiss={() => setShown(false)} testId="kit-gallery-callout-danger">
          {t("calloutDanger")}
        </Callout>
      )}
      <Callout tone="neutral" testId="kit-gallery-callout-neutral">{t("calloutNeutral")}</Callout>
    </div>
  );
}

/** A framed demo box, so a demo page header or 404 reads as a picture of a page, not as the gallery's own heading. */
function DemoPage({ children }: { children: ReactNode }) {
  return (
    <div style={{ border: `1px dashed ${K.line}`, borderRadius: RADIUS.lg, padding: SPACE.lg, minWidth: 0, background: K.bg }}>
      {children}
    </div>
  );
}

function PageHeaderDemo() {
  const t = useT(GALLERY_NAV_MESSAGES);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md, minWidth: 0 }}>
      <Labelled label={t("pageHeaderIa")}>
        <DemoPage>
          <PageIaProvider value={{ title: t("notFoundList"), section: "AA Catalogue" }}>
            <PageHeader documentTitle="" description={t("pageHeaderIaDesc")} />
          </PageIaProvider>
        </DemoPage>
      </Labelled>
      <Labelled label={t("pageHeaderBack")}>
        <DemoPage>
          <PageHeader documentTitle="" title={t("pageHeaderItem")} back={{ href: "#kit-gallery-list", label: t("pageHeaderList") }} />
        </DemoPage>
      </Labelled>
    </div>
  );
}

export function NavPatternEntries({ Entry }: { Entry: EntryFrame }) {
  const t = useT(GALLERY_NAV_MESSAGES);
  return (
    <>
      <Entry id="tabs-v2" title={t("tabsTitle")}>
        <TabsDemo />
      </Entry>
      <Entry id="callout" title={t("calloutTitle")}>
        <CalloutDemo />
      </Entry>
      <Entry id="page-header-v2" title={t("pageHeaderTitle")}>
        <PageHeaderDemo />
      </Entry>
      <Entry id="page-not-found" title={t("notFoundTitle")}>
        <DemoPage>
          <PageNotFound homeHref="#kit-gallery-home" back={{ href: "#kit-gallery-places", label: t("notFoundList") }}
            testId="kit-gallery-not-found" />
        </DemoPage>
      </Entry>
    </>
  );
}
