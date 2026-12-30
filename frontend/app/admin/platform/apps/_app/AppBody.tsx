"use client";
// app/admin/platform/apps/_app/AppBody.tsx — AA-1300: everything the console knows about one app (AA-884): why it has its
// status, its traffic of the last 24 h, its own part (commit, workers, health answers, jobs, spend) and its links: the
// body of the drawer of the Ecosystem status page (AppDrawer.tsx). Read only; no deploy / scale button (S241).
// S243, one health definition: `overall` (backend api/services/app_health.py) is the worst of the app's own check and
// its CloudWatch traffic of the last 24 h.

import { K, RADIUS, SPACE, TYPE, useLang, useT } from "../../../../_kit";
import { APP_REGISTRY, isPlatformAppId } from "@/lib/apps";
import { fmtCount } from "@/lib/numberFormat";
import { reasonText } from "@/lib/healthReasons";
import { fmtMs } from "@/lib/opsStatus";
import { basisText, type AppCard, type AppTraffic } from "@/lib/platform";
import { BASIS_MESSAGES } from "@/lib/platform.messages";
import { APPS } from "../messages";
import { CisBody } from "./CisBody";
import { CrmJobs } from "./CrmJobs";
import { ProbeBody } from "./ProbeBody";
import { TripPlannerBody } from "./TripPlannerBody";
import { ExtLink, mutedStyle, noteStyle, useAdminLabel } from "./parts";

function HealthReason({ card }: { card: AppCard }) {
  const lang = useLang();
  if (!card.overall) return null;
  return (
    <div data-testid={`platform-app-${card.id}-health`} style={{ fontSize: TYPE.small, color: K.body, lineHeight: 1.45 }}>
      {reasonText(card.overall, lang)}
      {card.overall.basis.length > 0 && (
        <span style={{ color: K.muted }}> · {basisText(card.overall.basis, BASIS_MESSAGES[lang])}</span>
      )}
    </div>
  );
}

/** Requests, server errors and p95 of an app with traffic numbers (not a "probe" app: AA-1127 C3, Partner CRM). */
function TrafficNumbers({ traffic }: { traffic: AppTraffic }) {
  const t = useT(APPS);
  const lang = useLang();
  return (
    <>
      <span>{t("requests", fmtCount(traffic.requests ?? 0, lang))}</span>
      <span style={{ color: traffic.errors ? K.danger : K.muted }}>
        {t("serverErrors", fmtCount(traffic.errors ?? 0, lang))}
      </span>
      <span>{t("within95", fmtMs(traffic.p95_ms))}</span>
    </>
  );
}

function Alarms({ traffic }: { traffic: AppTraffic }) {
  const t = useT(APPS);
  if (traffic.alarms_total == null) return null;
  return (
    <span style={{ color: traffic.alarms_firing ? K.danger : K.muted }}>
      {traffic.alarms_firing ? t("alarmsFiring", traffic.alarms_firing) : t("alarmsQuiet", traffic.alarms_total)}
    </span>
  );
}

/** The CloudWatch traffic the status is partly based on. */
function TrafficLine({ traffic }: { traffic: AppTraffic | null | undefined }) {
  const t = useT(APPS);
  if (!traffic) return <div style={noteStyle}>{t("noTraffic")}</div>;
  const src = traffic.kind === "lambda" ? "Lambda" : "API Gateway";
  const hours = traffic.window_hours ?? 24;
  return (
    <div data-testid="platform-app-traffic" title={t("trafficTitle", src, (traffic.resources ?? []).join(" + "), hours)}
      style={{ ...mutedStyle, display: "flex", flexWrap: "wrap", gap: `${SPACE["2xs"]} ${SPACE.md}`,
        padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: RADIUS.md, background: K.bg, minWidth: 0 }}>
      <span style={{ color: K.body, fontWeight: 600 }}>{t("lastHours", hours)}</span>
      {traffic.kind === "probe" ? <span>{t("noTrafficNumbers")}</span> : <TrafficNumbers traffic={traffic} />}
      <Alarms traffic={traffic} />
    </div>
  );
}

/** The part only this app has. The CRM's jobs are asked only here, so only for the CRM. */
function OwnPart({ card }: { card: AppCard }) {
  const t = useT(APPS);
  switch (card.id) {
    case "cis": return <CisBody card={card} />;
    case "booking": return <ProbeBody card={card} name={t("nameBooking")} base="/booking" />;
    case "crm": return <><ProbeBody card={card} name={t("nameCrm")} base="/crm" /><CrmJobs /></>;
    case "tripplanner": return <TripPlannerBody card={card} />;
    default: return null;
  }
}

export function AppBody({ card }: { card: AppCard }) {
  const t = useT(APPS);
  const adminLabel = useAdminLabel();
  return (
    <>
      <HealthReason card={card} />
      <TrafficLine traffic={card.traffic} />
      <OwnPart card={card} />
      <div style={{ display: "flex", gap: SPACE.md, flexWrap: "wrap", borderTop: `1px solid ${K.line}`, paddingTop: SPACE.sm }}>
        {isPlatformAppId(card.id) && <ExtLink href={APP_REGISTRY[card.id].adminUrl}>{adminLabel(card.id)}</ExtLink>}
        <ExtLink href={card.repo_url}>{t("repository")}</ExtLink>
      </div>
    </>
  );
}
