// frontend/lib/aiGatewayTabs.ts — AA-1310: how the sections of the AI gateway page (`?tab=`, lib/aiGateway.ts TAB_KEYS)
// are grouped into its five tabs. Pure (lib/aa1310BudgetHealth.test.mjs).

import type { TabKey } from "./aiGateway";

/** AA-1310: the five tabs of the page and the `?tab=` values each one holds. The values did not change, so every old
 *  link opens its section; a tab with more than one section shows a second, smaller switch. */
export const TAB_GROUPS = {
  providers: ["providers"],
  routes: ["routing", "controls", "trace", "guide"],
  models: ["models"],
  budgets: ["budgets"],
  calls: ["calls", "batches"],
} as const satisfies Record<string, readonly TabKey[]>;
export type TabGroup = keyof typeof TAB_GROUPS;
export const TAB_GROUP_KEYS = Object.keys(TAB_GROUPS) as TabGroup[];

/** The page tab that holds a `?tab=` value. */
export function tabGroupOf(tab: TabKey): TabGroup {
  return TAB_GROUP_KEYS.find((g) => (TAB_GROUPS[g] as readonly TabKey[]).includes(tab)) ?? "providers";
}
