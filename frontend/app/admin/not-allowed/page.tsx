"use client";
// app/admin/not-allowed/page.tsx — AA-1431 (standard roles, each role sees only its tabs): where the proxy sends a page
// the person's capabilities open but their role's tabs hide (proxy.ts sessionGate, lib/rbac.ts hiddenByTabs). Every
// staff role may open it (lib/rbac.ts PAGE_RULES) and it is never a tab, so it cannot loop. It links to the role's
// start page. Kit components only.

import { ShieldOff } from "lucide-react";
import { EmptyState, KitLink, PageFrame, PageHeader, useAdminIdentity, useT } from "../../_kit";
import { landingPage } from "@/lib/rbac";
import { NOT_ALLOWED } from "./messages";

export default function NotAllowedPage() {
  const t = useT(NOT_ALLOWED);
  const { role } = useAdminIdentity();
  return (
    <PageFrame>
      <PageHeader title={t("header")} />
      <div data-testid="not-allowed">
        <EmptyState icon={<ShieldOff size={28} />} title={t("title")} description={t("description")}
          action={role ? <KitLink href={landingPage(role)}>{t("back")}</KitLink> : undefined} />
      </div>
    </PageFrame>
  );
}
