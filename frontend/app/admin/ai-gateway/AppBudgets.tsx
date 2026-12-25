"use client";
// app/admin/ai-gateway/AppBudgets.tsx — AA-1310: the per-app caps of the Budgets tab. The daily budget of each app is
// edited here only: AppProfilesCard (AI switch, default daily budget) and TripPlanner's caps, whose combined cap is that
// app's daily budget.

import { TripPlannerCapsSection } from "../platform/apps/TpStageCaps";
import AppProfilesCard from "./AppProfilesCard";

export default function AppBudgets() {
  return <><AppProfilesCard /><TripPlannerCapsSection /></>;
}
