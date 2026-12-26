"use client";
// app/admin/platform/audit/page.tsx — AA-884 (S241 GĐ8): Platform › People & access › Audit log.
// See AuditLog.tsx. Admin only (lib/rbac.ts PAGE_RULES /admin/platform).
import { Suspense } from "react";
import AuditLog from "./AuditLog";

export default function PlatformAuditPage() {
  // The filters live in the URL (useSearchParams), so the page waits for them inside a Suspense boundary.
  return <Suspense fallback={null}><AuditLog /></Suspense>;
}
