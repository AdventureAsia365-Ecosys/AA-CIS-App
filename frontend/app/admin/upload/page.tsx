"use client";
// app/admin/upload/page.tsx — Import tours (A0). The page only imports (AA-1307): files, options, preview, Duplicate
// Review, result, and the recent imports. The tours ready for rewrite, their trash and restore are on Rewrite
// (app/admin/s1-rewrite/ToursReady.tsx).

import { Suspense, useCallback, useState } from "react";
import { PageFrame, PageHeader, useT } from "../../_kit";
import { ImportFlow } from "./ImportFlow";
import { UP } from "./messages";
import { RecentImports } from "./RecentImports";

export default function UploadPage() {
  const t = useT(UP);
  const [refreshKey, setRefreshKey] = useState(0);
  const onSaved = useCallback(() => setRefreshKey((k) => k + 1), []);
  return (
    <PageFrame>
      <PageHeader title={t("title")} description={t("subtitle")} />
      <ImportFlow onSaved={onSaved} refreshKey={refreshKey} />
      {/* AA-1235: the filters read the URL, so the section sits in a Suspense boundary. */}
      <Suspense fallback={null}>
        <RecentImports refreshKey={refreshKey} onUndone={onSaved} />
      </Suspense>
    </PageFrame>
  );
}
