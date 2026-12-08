"use client";
// app/admin/today/page.tsx — AA-1254 (root ADR 0025 "Today inbox", concept A): the CIS landing page. What waits on the
// signed-in person, the most urgent first, in the kit NeedsYouNow bands Late → Due today → Decide → Do → Keep an eye
// on. Replaces My work (/admin/my-work redirects here with its query string, next.config.ts).
//
// One source: GET /api/admin/my-work/summary?items=5 (BFF → api/routers/admin_my_work.py, open_items.v1). The rows are
// built by lib/openItems.ts: a queue that fits in its listed items shows its items by name, a larger one shows as one
// row with its count; each row opens its page with the same filter the count used. The bell's unread alerts are one
// Keep an eye on row. The platform rows come from the Ecosystem status page's own answer (usePlatformStatus.ts, its own
// source chip), so Today's platform count is the page's "N things need you" (one number, journey T1). The "Deploys"
// chip (tech lead) says whether a backend deploy must wait (a CIS job queued or running, or a rerun wave open; CIS
// only). The business owner does not see the Engineering rows or the chip (display only). Loaded on open and on
// Refresh: no polling.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, RefreshCw } from "lucide-react";
import Link from "next/link";
import {
  Badge, Button, ErrorState, K, NeedsYouNow, PageFrame, PageHeader, apiGet, sans, useAdminIdentity, useT, SPACE,
  TYPE, type NeedsSource, type Translator,
} from "../../_kit";
import { appPageUrl } from "@/lib/apps";
import { TODAY_API, type MyWorkSummary } from "@/lib/myWork";
import { deployChip, hidesEngineering, platformRows, todayRows } from "@/lib/openItems";
import { can } from "@/lib/rbac";
import { MY_WORK } from "./messages";
import { usePlatformStatus, type PlatformStatus } from "./usePlatformStatus";

const KEY = ["today-open-items"] as const;

export default function TodayPage() {
  const t = useT(MY_WORK);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: KEY, queryFn: () => apiGet<MyWorkSummary>(TODAY_API), retry: false });
  const data = q.data;
  const platform = usePlatformStatus(useAdminIdentity().role, data, t("platformSource"));
  const refresh = () => { void qc.invalidateQueries({ queryKey: KEY }); if (platform.on) platform.refresh(); };

  return (
    <PageFrame>
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={<HeaderActions data={data} fetching={q.isFetching} onRefresh={refresh} />}
      />
      {q.isError && !data
        ? <ErrorState message={errorText(q.error) || t("loadError")} onRetry={refresh} />
        : <TodayList data={data} failed={q.isError} onRetry={refresh} platform={platform} />}
      {hidesEngineering(data) && (
        <p data-testid="today-engineering-hidden" style={note}>{t("engineeringHidden")}</p>
      )}
    </PageFrame>
  );
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "";
}

/** The CIS source chip: the time the summary was built, or its loading / error state. */
function cisSource(data: MyWorkSummary | undefined, failed: boolean, onRetry: () => void): NeedsSource {
  const state = failed ? "error" : data ? "ok" : "loading";
  return { id: "cis", label: "CIS", state, checkedAt: data?.generated_at ?? null, onRetry };
}

/** The kit NeedsYouNow with the rows of the CIS summary and of the status page (lib/openItems.ts). */
function TodayList({ data, failed, onRetry, platform }: {
  data: MyWorkSummary | undefined; failed: boolean; onRetry: () => void; platform: PlatformStatus;
}) {
  const t = useT(MY_WORK);
  const cis = todayRows(data, {
    queueLabel: (key) => t(key as Parameters<typeof t>[0]),
    open: t("open"),
    alerts: t("alertsUnread"),
  }, { statusSource: platform.on });
  const rows = cis && [...cis, ...platformRows(platform.data?.verdict, { label: t("platformNeedsYou"), open: t("open") })];
  const sources = [cisSource(data, failed, onRetry), ...(platform.source ? [platform.source] : [])];
  return (
    <div data-testid="today-list">
      {/* the smoke's ready marker: only once the summary answered, never on the loading skeleton */}
      {data && <span data-testid="today-ready" hidden />}
      <NeedsYouNow
        rows={rows}
        sources={sources}
        now={data ? Date.parse(data.generated_at) : 0}
        linkAs={Link}
        nextJob={nextJob(data, t)}
      />
    </div>
  );
}

/** With nothing counted waiting: the biggest Keep an eye on queue, so an empty page still points at useful work. */
function nextJob(data: MyWorkSummary | undefined, t: Translator<typeof MY_WORK.en>) {
  const watch = (data?.tiles ?? []).filter((x) => x.group === "watch" && x.available && (x.count ?? 0) > 0 && x.href)
    .sort((a, b) => (b.count ?? 0) - (a.count ?? 0))[0];
  if (!watch) return undefined;
  return { label: t("nextWatch", t(watch.key as Parameters<typeof t>[0]), watch.count ?? 0), href: watch.href! };
}

/** The deploy chip (tech lead), "Booking: My work" (content roles) and Refresh. */
function HeaderActions({ data, fetching, onRefresh }: {
  data: MyWorkSummary | undefined; fetching: boolean; onRefresh: () => void;
}) {
  const t = useT(MY_WORK);
  const role = useAdminIdentity().role;
  return (
    <span style={{ display: "inline-flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap" }}>
      <DeployChip data={data} />
      {can(role, "content.write") && (
        <a href={appPageUrl("booking", "/")} title={t("bookingLinkTitle")} data-testid="today-booking-link"
          style={bookingLink}>
          {t("bookingLink")} <ExternalLink size={12} />
        </a>
      )}
      <Button variant="secondary" size="sm" onClick={onRefresh} disabled={fetching}>
        <RefreshCw size={13} /> {fetching ? t("refreshing") : t("refresh")}
      </Button>
    </span>
  );
}

function DeployChip({ data }: { data: MyWorkSummary | undefined }) {
  const t = useT(MY_WORK);
  const state = deployChip(data);
  if (!state) return null;
  const reasons = (data?.deploy_hold?.reasons ?? []).join("; ");
  const view = {
    hold: { tone: "danger" as const, label: t("deployHold"), title: t("deployHoldTitle", reasons) },
    clear: { tone: "success" as const, label: t("deployClear"), title: t("deployClearTitle") },
    unknown: { tone: "warning" as const, label: t("deployUnknown"), title: t("deployUnknownTitle") },
  }[state];
  return (
    <span data-testid="today-deploy-chip" data-state={state} title={view.title}>
      <Badge tone={view.tone}>{view.label}</Badge>
    </span>
  );
}

const note: React.CSSProperties = { margin: `${SPACE.md} 0 0`, fontSize: TYPE.caption, color: K.muted, fontFamily: sans };

const bookingLink: React.CSSProperties = {
  display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.small, fontWeight: 600,
  color: K.accentDeep, textDecoration: "none", whiteSpace: "nowrap", fontFamily: sans,
};
