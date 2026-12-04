"use client";
// app/admin/platform/web-vitals/page.tsx — AA-1201: Platform › Web Vitals (p75 per app, route and day). See
// WebVitalsPage.tsx. Admin only (lib/rbac.ts PAGE_RULES /admin/platform; backend ops.read).
import { Suspense } from "react";
import WebVitalsPage from "./WebVitalsPage";

export default function PlatformWebVitalsPage() {
  // The range, app and route live in the URL (useSearchParams): a Suspense boundary for `next build`.
  return (
    <Suspense>
      <WebVitalsPage />
    </Suspense>
  );
}
