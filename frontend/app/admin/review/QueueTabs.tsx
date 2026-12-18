"use client";
// app/admin/review/QueueTabs.tsx — AA-1302 (S315): the Review Queue's three tabs (Needs a fix · Ready to approve ·
// Held by policy) with the count of each under the other filters (GET /admin/review-queue facets.tabs, one SQL per tab
// in services/quality/review_tabs.py, so a tab's count is the total it lists). Only on the pending view; the open tab
// lives in ?tab= (a reload keeps it).

import { SPACE, Tabs, useT } from "../../_kit";
import { REVIEW_TABS, type ReviewTab, type ReviewTabFilter, type TabCounts } from "@/lib/reviewTabs";
import { Q } from "./queue.messages";

const LABEL: Record<ReviewTab, { label: "tabFix" | "tabReady" | "tabPolicy";
  title: "tabFixTitle" | "tabReadyTitle" | "tabPolicyTitle" }> = {
  fix: { label: "tabFix", title: "tabFixTitle" },
  ready: { label: "tabReady", title: "tabReadyTitle" },
  policy: { label: "tabPolicy", title: "tabPolicyTitle" },
};

export function QueueTabs({ active, counts, onChange }: {
  active: ReviewTabFilter; counts: TabCounts | undefined; onChange: (tab: ReviewTab) => void;
}) {
  const t = useT(Q);
  const tabs = REVIEW_TABS.map((k) => ({ key: k, label: t(LABEL[k].label), title: t(LABEL[k].title),
    count: counts?.[k] ?? undefined }));
  return (
    <Tabs tabs={tabs} active={active} onChange={(k) => onChange(k as ReviewTab)} variant="underline"
      ariaLabel={t("tabsAria")} testId="review-tabs" urlParam="tab" style={{ marginBottom: SPACE.md }} />
  );
}
