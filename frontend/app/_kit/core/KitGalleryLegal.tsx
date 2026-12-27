// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitGalleryLegal.tsx
// The kit gallery entry of LegalDocument (AA-1346): header, notice, "In brief", contents, the generated AI facts.
// KitGallery passes its Entry frame in, like KitGalleryRecord.tsx. Invented names only.

import type { ReactNode } from "react";
import { Callout } from "./Callout";
import { GALLERY_LEGAL_MESSAGES } from "./kitGalleryLegal.messages";
import { LegalAiFacts, LegalDocument, LegalSection } from "./LegalDocument";
import { K, RADIUS, SPACE, sans } from "./tokens";
import { useLang, useT } from "./useI18n";

type EntryFrame = (p: { id: string; title: string; children: ReactNode }) => ReactNode;

export function LegalDocumentEntry({ Entry }: { Entry: EntryFrame }) {
  const t = useT(GALLERY_LEGAL_MESSAGES);
  const lang = useLang();
  return (
    <Entry id="legal-document" title={t("entry")}>
      <div style={{ fontFamily: sans, background: K.bg, border: `1px dashed ${K.line}`, borderRadius: RADIUS.lg, padding: SPACE.lg }}>
        <LegalDocument
          lang={lang}
          testId="kit-gallery-legal-document"
          title={t("title")}
          status={t("status")}
          meta={t("meta")}
          notice={<Callout tone="accent">{t("notice")}</Callout>}
          intro={<p>{t("intro")}</p>}
          inBrief={[{ section: "gallery-legal-collect", text: t("collect") }]}
        >
          <LegalSection id="gallery-legal-collect" title={t("collectTitle")}>
            <p>{t("collect")}</p>
            <p>{t("collectMore")}</p>
          </LegalSection>
          <LegalSection id="gallery-legal-ai" title={t("aiTitle")}>
            <LegalAiFacts
              lang={lang}
              facts={[{
                key: "ideas", title: t("factTitle"), purpose: t("factPurpose"), providers: [t("factProvider")],
                data: t("factData"), check: t("factCheck"),
              }]}
            />
            <p>{t("aiAfter")}</p>
          </LegalSection>
          <LegalSection id="gallery-legal-contact" title={t("contactTitle")}><p>{t("contact")}</p></LegalSection>
        </LegalDocument>
      </div>
    </Entry>
  );
}
