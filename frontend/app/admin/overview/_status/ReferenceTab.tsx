"use client";
// app/admin/overview/_status/ReferenceTab.tsx — AA-1300: what is looked up on demand: services, external checks, shared
// resources, delivery, events, the assistant's record (look-up, hit rate, recorded incidents), the sources of this tab
// and the background producers, the web frontend of each app, links to the detail pages. Its answer is GET /admin/overview/status?part=reference.

import { useT, SPACE } from "../../../_kit";
import { sectionOr, type SetView, type StatusResp, type View } from "@/lib/opsStatus";
import { p2Sections } from "@/lib/opsStatusP2";
import { FrontendsSection } from "../../platform/apps/_app/Frontends";
import { ASSIST } from "../assist.messages";
import { AssistLookup } from "./AssistLookup";
import { TrackRecord } from "./AssistOutcome";
import { AssistReplays } from "./AssistReplays";
import { ExternalCard } from "./External";
import { ResourcesCard } from "./Panels";
import { ServicesCard } from "./Services";
import { DeliveryCard, DrillLinks, EventsCard, SourcesCard } from "./Timeline";
import { Card } from "./ui";

function AssistantCard() {
  const t = useT(ASSIST);
  return (
    <Card title={t("assistTitle")} testId="status-assistant">
      <TrackRecord />
      <AssistLookup />
      <AssistReplays />
    </Card>
  );
}

export function ReferenceTab({ data, view, setView, openApp }: {
  data: StatusResp; view: View; setView: SetView; openApp: (id: string) => void;
}) {
  const s = data.sections;
  return (
    <>
      <ServicesCard section={sectionOr(s.runtimes)} view={view} setView={setView} openApp={openApp} />
      <ExternalCard section={p2Sections(data).external} view={view} />
      <div style={{ display: "grid", gap: SPACE.lg, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 460px), 1fr))" }}>
        <ResourcesCard section={sectionOr(s.resources)} />
        <DeliveryCard section={sectionOr(s.delivery)} />
      </div>
      <EventsCard section={sectionOr(s.events)} range={data.range} view={view} setView={setView} />
      <AssistantCard />
      <SourcesCard rows={data.sources} staleFactor={data.thresholds.stale_factor?.value ?? null}
        pipelines={data.pipelines} />
      <FrontendsSection />
      <DrillLinks />
    </>
  );
}
