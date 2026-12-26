// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitGalleryRecord.tsx
// The kit gallery entries of the record page patterns (S300 UI audit P2-11 / P2-13): RecordLayout (three columns, and one
// column for a tab with a wide table), FactList (grid and rows; an empty, a long and a copied value), the KitLink looks and
// CenteredCard. KitGallery passes its Entry frame in, like KitGalleryNav.tsx. Invented names only.

import { useState, type ReactNode } from "react";
import { Badge } from "./Badge";
import { Button } from "./Buttons";
import { CenteredCard } from "./CenteredCard";
import { Fact, FactList } from "./FactList";
import { Field, Input } from "./FormControls";
import { KitLink } from "./KitLink";
import { GALLERY_RECORD_MESSAGES } from "./kitGalleryRecord.messages";
import { PageHeader } from "./primitives";
import { RecordLayout } from "./RecordLayout";
import { Section } from "./Section";
import { K, RADIUS, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

type EntryFrame = (p: { id: string; title: string; children: ReactNode }) => ReactNode;

const LONG_URL = "https://example.com/river-lantern-travel/contracts/2026/northern-valley-loop-and-coast-extension";
const PHONE = "+00 000 000 000";

function RecordDemo({ wideTab = false }: { wideTab?: boolean }) {
  const t = useT(GALLERY_RECORD_MESSAGES);
  const [tab, setTab] = useState(wideTab ? "contracts" : "overview");
  return (
    <div style={{ border: `1px dashed ${K.line}`, borderRadius: RADIUS.lg, padding: SPACE.lg, minWidth: 0, background: K.bg }}>
      <RecordLayout
        testId={wideTab ? "kit-gallery-record-wide" : "kit-gallery-record"}
        wideTab={wideTab}
        header={<PageHeader documentTitle="" title="River Lantern Travel" back={{ href: "#kit-gallery-suppliers", label: t("suppliers") }}
          actions={<Button variant="secondary">{t("edit")}</Button>} />}
        factsSummary={[{ label: t("country"), value: t("countryValue") }, { label: t("phone"), value: PHONE }]}
        facts={
          <Section title={t("contact")}>
            <FactList layout="rows">
              <Fact label={t("country")}>{t("countryValue")}</Fact>
              <Fact label={t("phone")}>{PHONE}</Fact>
              <Fact label={t("website")} />
            </FactList>
          </Section>
        }
        tabs={{
          tabs: [
            { key: "overview", label: t("overview") }, { key: "contracts", label: t("contracts"), count: 3 },
            { key: "history", label: t("history") },
          ],
          active: tab, onChange: setTab, ariaLabel: wideTab ? t("sectionsWide") : t("sections"),
        }}
        side={<Section title={t("people")}><Badge tone="accent">Mira Holt</Badge></Section>}
        factsLabel={wideTab ? t("factsWide") : undefined}
        sideLabel={wideTab ? t("peopleWide") : undefined}
      >
        <Section title={t(tab === "contracts" ? "contracts" : tab === "history" ? "history" : "overview")}>{t("tabBody")}</Section>
      </RecordLayout>
    </div>
  );
}

function FactsDemo() {
  const t = useT(GALLERY_RECORD_MESSAGES);
  const facts = (
    <>
      <Fact label={t("country")}>{t("countryValue")}</Fact>
      <Fact label={t("code")} mono copy="REC-0042">REC-0042</Fact>
      <Fact label={t("notes")} />
      <Fact label={t("document")} wide><KitLink look="external" href={LONG_URL}>{LONG_URL}</KitLink></Fact>
    </>
  );
  return (
    <div style={{ display: "grid", gap: SPACE.lg, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 320px), 1fr))" }}>
      <Section title={t("factsGrid")}><FactList>{facts}</FactList></Section>
      <Section title={t("factsRows")}><FactList layout="rows">{facts}</FactList></Section>
    </div>
  );
}

function LinksDemo() {
  const t = useT(GALLERY_RECORD_MESSAGES);
  return (
    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.xl, fontSize: TYPE.small, color: K.body }}>
      <KitLink look="back" href="#kit-gallery-suppliers">{t("backSuppliers")}</KitLink>
      <span>{t("linkText")} <KitLink look="inline" href="#kit-gallery-rule">{t("linkInline")}</KitLink>.</span>
      <KitLink look="external" href="https://example.com/">{t("linkExternal")}</KitLink>
    </div>
  );
}

function CenteredCardDemo() {
  const t = useT(GALLERY_RECORD_MESSAGES);
  const logo = <span style={{ fontSize: TYPE.h3, fontWeight: 700, color: K.accentDeep }}>River Lantern</span>;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 320px), 1fr))", background: K.bg, borderRadius: RADIUS.lg }}>
      <CenteredCard logo={logo} title={t("signIn")} description={t("signInText")} footer={t("signInHelp")}
        actions={<Button variant="primary">{t("signIn")}</Button>}>
        <Field label={t("email")}><Input type="email" autoComplete="off" /></Field>
      </CenteredCard>
      <CenteredCard align="center" title={t("linkExpired")} description={t("linkExpiredText")}
        actions={<Button variant="secondary">{t("askLink")}</Button>} />
    </div>
  );
}

export function RecordPatternEntries({ Entry }: { Entry: EntryFrame }) {
  const t = useT(GALLERY_RECORD_MESSAGES);
  return (
    <>
      <Entry id="record-layout" title={t("recordTitle")}><RecordDemo /></Entry>
      <Entry id="record-layout-wide" title={t("recordWideTitle")}><RecordDemo wideTab /></Entry>
      <Entry id="fact-list" title="FactList"><FactsDemo /></Entry>
      <Entry id="kit-link" title={t("linksTitle")}><LinksDemo /></Entry>
      <Entry id="centered-card" title="CenteredCard"><CenteredCardDemo /></Entry>
    </>
  );
}
