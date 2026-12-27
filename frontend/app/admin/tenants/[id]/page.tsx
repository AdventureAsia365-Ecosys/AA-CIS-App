"use client";
// app/admin/tenants/[id]/page.tsx — AA-1039 R6 rest (root ADR 0019 d13, IA §6.2): Tenant 360 as a route. A row of the
// tenant list opens /admin/tenants/<id>; `?tab=<key>` opens one of its tabs or sections (AI gateway › Budgets links
// `?tab=cost`; lib/tenant360Tabs.ts). The tenant row comes from the same scoped list the list page reads (GET
// /admin/tenants: the backend filters it to the caller's tenant book, api/core/tenant_scope.py), so a tenant outside
// the book reads "not found", never a 403 page. Suspend, offboard and restore stay in the list's row menu; the record
// itself is _components/TenantDetail.tsx.

import { Suspense } from "react";
import { useParams } from "next/navigation";
import { EmptyState, ErrorState, PageFrame, PageHeader, useT } from "../../../_kit";
import { RouteLoading } from "../../../_kit/core/RouteStates";
import { TenantDetail } from "../_components/TenantDetail";
import { useTenants } from "../_components/useTenants";
import { TEN } from "../messages";

export default function Tenant360Page() {
  // TenantDetail reads useSearchParams() (the open tab), which needs a Suspense boundary in the App Router.
  return (
    <Suspense fallback={null}>
      <Tenant360 />
    </Suspense>
  );
}

function Tenant360() {
  const tr = useT(TEN);
  const params = useParams<{ id: string }>();
  const tenantId = typeof params?.id === "string" ? decodeURIComponent(params.id) : "";
  const listQ = useTenants();
  const tenant = listQ.data?.find((x) => x.tenant_id === tenantId) ?? null;

  if (tenant) {
    return (
      <PageFrame>
        <div data-testid="tenant360-ready">
          <TenantDetail key={tenant.tenant_id} tenant={tenant} fresh={listQ.isFetchedAfterMount} onChanged={() => listQ.refetch()} />
        </div>
      </PageFrame>
    );
  }
  if (listQ.isPending) return <PageFrame><RouteLoading /></PageFrame>;
  return (
    <PageFrame>
      <PageHeader title={tr("tenantObject")} breadcrumbs={[{ label: tr("title"), href: "/admin/tenants" }]} />
      {listQ.isError
        ? <ErrorState message={tr("loadError")} onRetry={() => listQ.refetch()} />
        : <EmptyState title={tr("tenantNotFound")} description={tr("tenantNotFoundBody")} />}
    </PageFrame>
  );
}
