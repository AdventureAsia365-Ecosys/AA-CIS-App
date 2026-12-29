"use client";
// app/admin/overview/_status/TrendsTab.tsx — AA-1300: what changes over the chosen range: the charts with the previous
// period, what changed, availability and error budget, jobs, cost, AI, agencies, the capacity forecast. Its answer is
// GET /admin/overview/status?part=trends. The charts (recharts) load with this tab only.

import dynamic from "next/dynamic";
import { LoadingScreen, SPACE } from "../../../_kit";
import { sectionOr, type SetView, type StatusResp, type View } from "@/lib/opsStatus";
import { p2Sections } from "@/lib/opsStatusP2";
import { AgenciesCard } from "./Agencies";
import { ForecastCard } from "./Capacity";
import { ChangesCard } from "./Changes";
import { AiCard, CostCard, JobsCard } from "./Panels";
import { SloCard } from "./Slo";
import { useST } from "./ui";

function ChartsLoading() {
  const t = useST();
  return <LoadingScreen message={t("loading")} />;
}

const SignalsCard = dynamic(() => import("./Signals").then((m) => m.SignalsCard), { ssr: false, loading: ChartsLoading });

export function TrendsTab({ data, view, setView }: { data: StatusResp; view: View; setView: SetView }) {
  const s = data.sections;
  return (
    <>
      <SignalsCard data={data} view={view} setView={setView} />
      <ChangesCard section={s.changes} view={view} setView={setView} />
      <SloCard section={p2Sections(data).slo} view={view} />
      <div style={{ display: "grid", gap: SPACE.lg, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 460px), 1fr))" }}>
        <JobsCard section={sectionOr(s.jobs)} view={view} setView={setView} />
        <CostCard section={sectionOr(s.cost)} />
      </div>
      <AiCard section={sectionOr(s.ai)} view={view} setView={setView} />
      <AgenciesCard view={view} />
      <ForecastCard section={s.forecast} />
    </>
  );
}
