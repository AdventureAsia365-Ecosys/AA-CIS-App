"use client";
// app/admin/ai-gateway/AppBudgets.tsx — AA-1310: the per-app caps of the Budgets tab. The daily budget of each app is
// edited here only: AppProfilesCard (AI switch, default daily budget) and TripPlanner's caps, whose combined cap is that
// app's daily budget. TripPlanner's caps are read from /admin/platform/apps: a role that may not read it (ai_ops) sees
// no refused panel; its TripPlanner line is in the strip.

import { canReadAdminPath } from "@/lib/rbac";
import { useAdminIdentity } from "../../_kit";
import { TripPlannerCapsSection } from "../platform/apps/TpStageCaps";
import AppProfilesCard from "./AppProfilesCard";

export default function AppBudgets() {
  const mayReadApps = canReadAdminPath(useAdminIdentity().role, "platform/apps");
  return <><AppProfilesCard />{mayReadApps && <TripPlannerCapsSection />}</>;
}
