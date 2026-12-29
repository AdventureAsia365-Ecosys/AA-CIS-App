"use client";
// app/admin/platform/apps/_app/Frontends.tsx — the web frontend of each app: a link only, none reports its version yet.
// AA-1300: on the Reference tab of the Ecosystem status page, and on the App health page while that page stays.

import { SPACE, Section, space, useT } from "../../../../_kit";
import { APP_REGISTRY, PLATFORM_APP_IDS } from "@/lib/apps";
import { APPS } from "../messages";
import { ExtLink, mutedStyle, useAdminLabel } from "./parts";

export function FrontendsSection() {
  const t = useT(APPS);
  const adminLabel = useAdminLabel();
  return (
    <Section title={t("frontends")} description={t("frontendsNote")} testId="platform-frontends"
      bodyStyle={{ display: "flex", flexWrap: "wrap", gap: `${SPACE.sm} ${space(5)}` }}>
      {PLATFORM_APP_IDS.map((id) => (
        <span key={id} style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap" }}>
          <ExtLink href={APP_REGISTRY[id].adminUrl}>{adminLabel(id)}</ExtLink>
          <span style={mutedStyle}>{t("noVersion")}</span>
        </span>
      ))}
    </Section>
  );
}
