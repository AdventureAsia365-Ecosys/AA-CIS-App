"use client";
// app/admin/tenant-qa/review-log/page.tsx — Tenant content QA › Review log (AA-560, AA-615): the tour rewrites a person
// has to look at, the totals of the social pieces, and the same signals per tenant and channel. Read-only. AA-1309: one
// filter bar (tenant, channel, dates) in the URL drives every section.

import { Suspense } from "react";
import SocialContentSubNav, { SocialContentSplit } from "../../_components/SocialContentSubNav";
import { FilterBar, PageFrame, PageHeader, SPACE, useT } from "../../../_kit";
import { useQaFilters } from "../_filters";
import { Escalations } from "./Escalations";
import { LOG } from "./messages";
import { PieceTotals, TenantChannelTotals } from "./Statistics";

function Log() {
  const { tenant, channel, dates } = useQaFilters();
  return (
    <div style={{ flex: 1, minWidth: 0, width: "100%", maxWidth: "100%" }}>
      <div style={{ marginBottom: SPACE.lg }}>
        <FilterBar testId="review-log-filters" selects={[tenant, channel]} dateRange={dates} />
      </div>
      <Escalations />
      <PieceTotals />
      <TenantChannelTotals />
    </div>
  );
}

export default function ReviewLogPage() {
  const t = useT(LOG);
  return (
    <PageFrame>
      <PageHeader title={t("pageTitle")} description={t("pageDescription")} />
      <SocialContentSplit gap={16} stack>
        <SocialContentSubNav active="review_log" />
        {/* the filters read the URL: useSearchParams needs a Suspense boundary for `next build` */}
        <Suspense fallback={null}><Log /></Suspense>
      </SocialContentSplit>
    </PageFrame>
  );
}
