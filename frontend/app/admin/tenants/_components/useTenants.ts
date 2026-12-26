"use client";
// app/admin/tenants/_components/useTenants.ts
// The tenants the caller may see (GET /admin/tenants, scoped to the tenant book by the API), suspended and offboarded
// ones included (AA-797). One query for the list (../page.tsx) and Tenant 360 (../[id]/page.tsx), so opening a tenant
// from the list shows it at once; each page still asks again when it opens.

import { useQuery } from "@tanstack/react-query";
import type { ColourLevels } from "@/lib/pageLimits";
import type { Tenant } from "./tenantRow";

export function useTenants() {
  return useQuery({
    queryKey: ["admin-tenants", "include_inactive"],
    staleTime: 0,
    queryFn: async () => {
      const res = await fetch("/api/admin/tenants?include_inactive=true");
      if (!res.ok) throw new Error(String(res.status));
      const d = (await res.json()) as { tenants?: Tenant[]; quota_levels?: ColourLevels };
      return (d.tenants ?? []).map((x): Tenant => ({ ...x, quota_levels: d.quota_levels }));
    },
  });
}
