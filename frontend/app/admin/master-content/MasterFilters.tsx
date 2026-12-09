"use client";
// app/admin/master-content/MasterFilters.tsx — AA-1235: the Master content list filters as a kit FilterBar. Every
// filter is a URL key (a reload or a shared link keeps it); the status tab is the `status` key, owned by the page's
// Tabs and cleared by "Clear filters" too. The ⌘K deep link `tour` stays its own key.

import { FilterBar, FRAME_INSET, K, SPACE, useT } from "../../_kit";
import { M } from "./messages";

/** The URL keys of the list filters. */
export const MF = { search: "q", country: "country", score: "score", version: "version", status: "status" } as const;

/** Every filter key set to null: "Clear filters" of the no-match state. */
export const CLEAR_MASTER_FILTERS: Record<string, null> = Object.fromEntries(Object.values(MF).map((k) => [k, null]));

export function MasterFilters({ countries, isPhone }: { countries: string[]; isPhone: boolean }) {
  const t = useT(M);
  const scoreOptions = [
    { label: "9.5+", value: "9.5+" },
    { label: "9.0+", value: "9.0+" },
    { label: "8.0+", value: "8.0+" },
    { label: t("lessThan8"), value: "below8" },
  ];
  const versionOptions = [
    { label: t("v1Only"), value: "v1" },
    { label: "v2+", value: "v2+" },
    { label: "v3+", value: "v3+" },
  ];
  return (
    <div style={{ padding: `${SPACE.sm} ${isPhone ? SPACE.lg : FRAME_INSET}` /* the kit frame inset */,
      borderBottom: `1px solid ${K.line}`, background: K.card, flexShrink: 0 }}>
      <FilterBar
        testId="master-content-filters"
        search={{ key: MF.search, placeholder: t("searchPlaceholder") }}
        selects={[
          { key: MF.country, label: t("colCountry"), allLabel: t("allCountries"), width: 180,
            options: countries.map((c) => ({ label: c, value: c })) },
          { key: MF.score, label: t("colScore"), allLabel: t("allScores"), options: scoreOptions },
          { key: MF.version, label: t("colVersions"), allLabel: t("allVersions"), options: versionOptions },
        ]}
        extraKeys={[MF.status]}
      />
    </div>
  );
}
