"use client";
// app/admin/spend/SpendMonthViews.tsx — the Spend tabs that are month views of their own (no day window, no tenant /
// account filters, their own loading): By app (CostByApp.tsx, AA-1039 R6 slice 3), Monthly bills (AwsBills.tsx,
// AA-1197) and Statement (CostStatement.tsx, AA-1197 slice 3). page.tsx lists MONTH_VIEW_TAB_ITEMS in its tabs, asks
// isMonthView(tab) and renders <MonthView />.

import { SPEND_APPS_TAB } from "@/lib/aiGateway";
import { SPEND_BILLS_TAB } from "@/lib/awsBills";
import { SPEND_STATEMENT_TAB } from "@/lib/costStatement";
import AwsBills from "./AwsBills";
import CostByApp from "./CostByApp";
import CostStatement from "./CostStatement";

export { SPEND_BILLS_TAB, SPEND_STATEMENT_TAB };

/** The month-view tabs of the Spend page, in tab order, with their COST message keys. */
export const MONTH_VIEW_TAB_ITEMS = [
  { key: SPEND_APPS_TAB, label: "tabApps" }, { key: SPEND_BILLS_TAB, label: "tabBills" },
  { key: SPEND_STATEMENT_TAB, label: "tabStatement" },
] as const;

const MONTH_VIEW_TABS: readonly string[] = MONTH_VIEW_TAB_ITEMS.map((x) => x.key);

/** Is this Spend tab a month view of its own? */
export function isMonthView(tab: string): boolean {
  return MONTH_VIEW_TABS.includes(tab);
}

/** The month view of `tab` (nothing for any other tab). `onOpenSpend` switches the page to its AI & data spend tab. */
export function MonthView({ tab, onOpenSpend }: { tab: string; onOpenSpend: () => void }) {
  if (tab === SPEND_APPS_TAB) return <CostByApp onOpenSpend={onOpenSpend} />;
  if (tab === SPEND_BILLS_TAB) return <AwsBills />;
  if (tab === SPEND_STATEMENT_TAB) return <CostStatement />;
  return null;
}
