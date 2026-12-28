"use client";
// AA-844: the daily scheduled sync, latest UTC day it ran. AA-1413: one entry per Drive source (label + country).
// AA-1458: the marker of the night's run (start, end, folders seen, folders linked to a tour, photos), summed by the
// API from that day's scheduled jobs (GET /admin/photos/summary last_scheduled.run). Moved out of page.tsx.
import { PageLink, Badge, Eyebrow, K, Section, SPACE, TYPE, mono, useFormat, useT, type Tone } from "../../_kit";
import { PH } from "./messages";

type ScheduledCountry = {
  source_id?: string; label?: string; country: string; status: string | null; errors: number | null;
  job_id: string | null; finished_at: string | null;
  // AA-1458: the counts of that source's job (null for a job older than the counts)
  started_at?: string | null; folders_seen?: number | null; folders_matched?: number | null;
};
type ScheduledRun = {
  started_at: string | null; finished_at: string | null; sources: number; folders_seen: number | null;
  folders_matched: number | null; images: number | null; downloaded: number | null;
};
export type LastScheduled = { day: string; countries: ScheduledCountry[]; all_ok: boolean; run?: ScheduledRun };

const inTextLink = { color: K.accentDeep, textDecoration: "underline", textUnderlineOffset: 2 } as const;
const caption = { fontFamily: mono, fontSize: TYPE.caption } as const;
const countOrDash = (n: number | null | undefined) => (n == null ? "—" : String(n));

function statusTone(c: ScheduledCountry): Tone {
  if (c.status === "succeeded") return c.errors ? "warning" : "success";
  if (c.status === "failed") return "danger";
  return c.status ? "warning" : "neutral";
}

function SourceChip({ c }: { c: ScheduledCountry }) {
  const t = useT(PH);
  const folders = c.folders_seen != null && c.folders_matched != null;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, padding: `${SPACE.xs} ${SPACE.sm}`,
                   border: `1px solid ${K.line}`, borderRadius: 8, maxWidth: "100%" }}>
      {c.label ?? c.country}
      <Badge tone={statusTone(c)}>{c.status ?? t("notRun")}</Badge>
      {c.errors != null && <span style={caption}>{t("errShort", c.errors)}</span>}
      {folders && <span style={caption}>{t("folderShort", c.folders_matched ?? 0, c.folders_seen ?? 0)}</span>}
      {c.job_id && <PageLink href={`/admin/jobs?job=${c.job_id}`} style={{ ...inTextLink, fontSize: TYPE.caption }}>{t("job")}</PageLink>}
    </span>
  );
}

function RunMarker({ run }: { run: ScheduledRun }) {
  const t = useT(PH);
  const { formatDateTime } = useFormat();
  const at = (s: string | null) => (s ? formatDateTime(s) : "—");
  return (
    <div data-testid="photo-sync-run" style={{ marginBottom: SPACE.sm }}>
      <div>{t("runTimes", at(run.started_at), run.finished_at ? at(run.finished_at) : t("runRunning"))}</div>
      <div style={caption}>
        {t("runCounts", countOrDash(run.folders_seen), countOrDash(run.folders_matched), countOrDash(run.images),
           countOrDash(run.downloaded))}
      </div>
    </div>
  );
}

export function DailySyncPanel({ lastScheduled }: { lastScheduled: LastScheduled | null }) {
  const t = useT(PH);
  return (
    <Section style={{ marginBottom: SPACE.lg }}>
      <Eyebrow>{t("dailySync")}</Eyebrow>
      {lastScheduled ? (
        <div style={{ fontSize: TYPE.small, color: K.body }}>
          <div style={{ marginBottom: SPACE.sm }}>
            {lastScheduled.day} {t("utc")} ·{" "}
            <Badge tone={lastScheduled.all_ok ? "success" : "warning"}>{lastScheduled.all_ok ? t("allClean") : t("needsLook")}</Badge>
          </div>
          {lastScheduled.run && <RunMarker run={lastScheduled.run} />}
          <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm }}>
            {lastScheduled.countries.map(c => <SourceChip key={c.source_id ?? c.country} c={c} />)}
          </div>
        </div>
      ) : <div style={{ fontSize: TYPE.small, color: K.muted }}>{t("noScheduled")}</div>}
    </Section>
  );
}
