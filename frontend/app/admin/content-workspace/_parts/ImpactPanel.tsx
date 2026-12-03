"use client";
// app/admin/content-workspace/_parts/ImpactPanel.tsx — AA-1181 (e): the impact box beside "Before you publish": which
// agencies, TripPlanner pages and Booking trip plans a publish of the tour reaches (GET …/tours/{id}/impact). Counts
// with expandable lists; agency names only within the caller's tenant scope. Fail soft: a part that cannot be read
// says so, and a failed load shows a note; the box never blocks the publish. Kit components only (ADR 0016).

import { useQuery } from "@tanstack/react-query";
import { K, Section, apiGet, useT, type Translator, SPACE, TYPE } from "../../../_kit";
import {
  aaPageKey, agenciesLine, bookingLine, impactUrl, tripplannerLine, type ImpactLine, type TourImpact,
} from "@/lib/contentWorkspaceImpact";
import { CW } from "../messages";
import { stack } from "./stack";

type T = Translator<typeof CW.en>;

/** The translated text of a line (every impact message takes numbers only: lib/contentWorkspaceImpact IMPACT_KEYS). */
function lineText(line: ImpactLine, t: T): string {
  return (t as unknown as (key: string, ...args: number[]) => string)(line.key, ...line.args);
}

const small: React.CSSProperties = { margin: 0, fontSize: TYPE.caption, color: K.muted };
const listStyle: React.CSSProperties = { margin: `${SPACE.xs} 0 0`, paddingLeft: SPACE.lg, fontSize: TYPE.caption, color: K.ink3,
  display: "grid", gap: SPACE.xs };

function Part({ testId, summary, open, children }: {
  testId: string; summary: string; open: boolean; children?: React.ReactNode;
}) {
  if (!open) return <p data-testid={testId} style={{ margin: 0, fontSize: TYPE.small, color: K.ink }}>{summary}</p>;
  return (
    <details data-testid={testId} style={{ fontSize: TYPE.small, color: K.ink }}>
      <summary style={{ cursor: "pointer", overflowWrap: "anywhere" }}>{summary}</summary>
      <div style={{ ...stack(4), marginTop: SPACE.xs }}>{children}</div>
    </details>
  );
}

function Agencies({ part, t }: { part: TourImpact["tenants"]; t: T }) {
  return (
    <Part testId="cw-impact-agencies" summary={lineText(agenciesLine(part), t)} open={part.available && part.count > 0}>
      <p style={small}>{t("impAgenciesNote")}</p>
      {part.items.length > 0 && (
        <ul style={listStyle}>
          {part.items.map((a) => (
            <li key={a.tenant_id} style={{ overflowWrap: "anywhere" }}>
              {a.name} · {t("impVersions", a.versions)}{a.own_text ? ` · ${t("impOwnText")}` : ""}
            </li>
          ))}
        </ul>
      )}
      {part.hidden > 0 && <p style={small}>{t("impHidden", part.hidden)}</p>}
    </Part>
  );
}

function TripPlanner({ part, t }: { part: TourImpact["tripplanner"]; t: T }) {
  return (
    <Part testId="cw-impact-tripplanner" summary={lineText(tripplannerLine(part), t)} open>
      <p style={{ margin: 0, fontSize: TYPE.caption, color: K.ink3 }}>{lineText({ key: aaPageKey(part.aa_page), args: [] }, t)}</p>
      {part.items.length > 0 && (
        <ul style={listStyle}>
          {part.items.map((s) => (
            <li key={s.tenant_id} style={{ overflowWrap: "anywhere" }}>
              {s.name} · {s.site_live ? t("impSiteLive") : t("impSiteOff")}
            </li>
          ))}
        </ul>
      )}
      {part.hidden > 0 && <p style={small}>{t("impHidden", part.hidden)}</p>}
      <p style={small}>{t("impTpBasis")}</p>
    </Part>
  );
}

function Booking({ part, t }: { part: TourImpact["booking"]; t: T }) {
  return (
    <Part testId="cw-impact-booking" summary={lineText(bookingLine(part), t)} open={part.available}>
      {part.from_price !== null && <p style={small}>{part.from_price ? t("impPrice") : t("impNoPrice")}</p>}
      <p style={small}>{t("impBookingNote")}</p>
    </Part>
  );
}

/** ``state`` is in the query key so the box reloads when the tour's state changes (a publish, a switch-off). */
export function ImpactPanel({ tourId, state }: { tourId: string; state: string }) {
  const t = useT(CW);
  const q = useQuery({
    queryKey: ["content-workspace-impact", tourId, state],
    queryFn: () => apiGet<TourImpact>(impactUrl(tourId)),
    retry: false,
  });
  return (
    <Section title={t("impTitle")} testId="cw-impact">
      <div style={stack(8)}>
        <p style={small}>{t("impIntro")}</p>
        {q.isLoading && <p style={small}>…</p>}
        {q.isError && <p data-testid="cw-impact-error" role="status" style={{ ...small, color: K.amberDeep }}>
          {t("impError")}</p>}
        {q.data && (
          <>
            <Agencies part={q.data.tenants} t={t} />
            <TripPlanner part={q.data.tripplanner} t={t} />
            <Booking part={q.data.booking} t={t} />
          </>
        )}
      </div>
    </Section>
  );
}
