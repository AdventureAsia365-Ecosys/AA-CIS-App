"use client";
// app/admin/overview/_status/NowTab.tsx — AA-1300: "is anything broken now?" on one 1440x900 screen: the AI spend
// anomaly (only when there is one), the verdict with its first attention rows, open incidents, one row per app.
// Its answer is GET /admin/overview/status?part=now, the same one Today reads.

import { sectionOr, type SetView, type StatusResp, type View } from "@/lib/opsStatus";
import { p2Sections } from "@/lib/opsStatusP2";
import { AppsCard } from "./Apps";
import { AnomalyBanner } from "./Capacity";
import { IncidentsCard } from "./Incidents";
import { SectionDown } from "./ui";
import { VerdictCard } from "./Verdict";

export function NowTab({ data, view, setView, openApp }: {
  data: StatusResp; view: View; setView: SetView; openApp: (id: string) => void;
}) {
  return (
    <>
      <AnomalyBanner section={data.sections.anomaly} view={view} />
      {data.verdict
        ? <VerdictCard verdict={data.verdict} view={view} setView={setView} rules={data.acks?.rules}
          canAck={!!data.viewer?.can_ack} trail={data.acks?.recent} limit={data.thresholds.status_now_items?.value} />
        : <SectionDown section={null} testId="status-verdict-down" />}
      <IncidentsCard data={data} />
      <AppsCard section={sectionOr(data.sections.apps)} slo={p2Sections(data).slo?.data} view={view} openApp={openApp} />
    </>
  );
}
