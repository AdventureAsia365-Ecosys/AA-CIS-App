"use client";
// app/admin/spend/SpendMonthViews.tsx — the Spend tabs that are month views of their own (no day window, no tenant /
// account filters, their own loading): By app (CostByApp.tsx, AA-1039 R6 slice 3) and Monthly bills (AwsBills.tsx,
// AA-1197). page.tsx asks isMonthView(tab) and renders <MonthView />.

import { SPEND_APPS_TAB } from "@/lib/aiGateway";
import { SPEND_BILLS_TAB } from "@/lib/awsBills";
import AwsBills from "./AwsBills";
import CostByApp from "./CostByApp";

export { SPEND_BILLS_TAB };

const MONTH_VIEW_TABS: readonly string[] = [SPEND_APPS_TAB, SPEND_BILLS_TAB];

/** Is this Spend tab a month view of its own? */
export function isMonthView(tab: string): boolean {
  return MONTH_VIEW_TABS.includes(tab);
}

/** The month view of `tab` (nothing for any other tab). `onOpenSpend` switches the page to its AI & data spend tab. */
export function MonthView({ tab, onOpenSpend }: { tab: string; onOpenSpend: () => void }) {
  if (tab === SPEND_APPS_TAB) return <CostByApp onOpenSpend={onOpenSpend} />;
  if (tab === SPEND_BILLS_TAB) return <AwsBills />;
  return null;
}
