"use client";
// app/admin/today/to-publish/page.tsx — AA-1406: the list behind Today's "Sent for your approval" (an approver: tour
// wording a writer sent and open fact drafts, never their own) and "Sent for approval: yours" (?mine=1, the writer).
// See ToPublishList.tsx. Covered by the /admin/today page rule (lib/rbac.ts); backend GET
// /admin/my-work/content-to-publish (content.publish | content.write).
import { Suspense } from "react";
import ToPublishList from "./ToPublishList";

export default function TodayToPublishPage() {
  // ?mine=1 lives in the URL (useSearchParams): a Suspense boundary for `next build`.
  return (
    <Suspense>
      <ToPublishList />
    </Suspense>
  );
}
