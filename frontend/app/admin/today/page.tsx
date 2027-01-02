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
// AA-1392: "Your job here" in the header opens the role guide (root docs/guides/roles-who-does-what.md, or its .vi.md
// copy in a Vietnamese UI) in the docs reader at the signed-in person's section (lib/roleGuide.ts: business owner
// marker, else settings.write, else content.write, else the roles nobody holds today). Every staff role reads the docs
// (docs.read); a role without it gets no link.
// AA-1404: above the list, a reviewer with elephant-riding tours to reword (the content writer) reads "Tours to reword
// (animal interaction): N" (the summary's policy_reword), linked to the Review Queue on those rows.
// AA-1409: under the list, an administrator who is not the business owner reads one count line, "Closed automatically
// yesterday: N" (the summary's closed_automatically), linked to the Review Queue on those rows.
// AA-1434 (standard roles, tech lead S314): a row is drawn only when its page opens for the viewer (capabilities AND the
// role's tabs, cis.platform.role_tabs; lib/rbac.ts canSeePage), so a role sees only the tiles of its tabs and an
// administrator every tile. The writer's own queue (the Review Queue rows assigned to her while she may not publish)
// is its own list "Your queue" above everything else, and is left out of the main list (lib/openItems.ts part).
// AA-1390 (root ADR 0025 decision 6): what waits for the person in Booking, counted by Booking, is a further source
// (GET /admin/today/peers, lib/peerRows.ts). Asked after the CIS summary answered, so it never holds the CIS rows back;
// while Booking is loading or did not answer the list never says "all clear".

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, ExternalLink, RefreshCw } from "lucide-react";
import Link from "next/link";
import {
  Badge, Button, ErrorState, K, NeedsYouNow, PageFrame, PageHeader, Section, apiGet, needsHasWork, sans, useAdminIdentity, useLocalized, useT,
  SPACE, TYPE, type KitLinkProps, type NeedsRow, type NeedsSource, type Translator,
} from "../../_kit";
import { useTodayPeers } from "../../_kit/useTodayPeers";
import { BOOKING_ADMIN_URL, appPageUrl } from "@/lib/apps";
import { bookingRows, bookingSource, type PeersRead, type PeerWords } from "@/lib/peerRows";
import { TODAY_API, closedAutomaticallyLine, policyRewordLine, type MyWorkSummary } from "@/lib/myWork";
import {
  deployChip, hasOwnQueue, hidesEngineering, nextWatchTile, platformRows, todayRows, type TodayText,
} from "@/lib/openItems";
import { can, canSeePage } from "@/lib/rbac";
import { ROLE_GUIDE, roleGuideHref, roleGuideSection } from "@/lib/roleGuide";
import { ROLE_GUIDE_VI } from "@/lib/roleGuide.vi";
import { useRoleTabs } from "../../_kit/useRoleTabs";
import { MY_WORK } from "./messages";
import { PEER_MESSAGES } from "./peers.messages";
import { usePlatformStatus, type PlatformStatus } from "./usePlatformStatus";

const KEY = ["today-open-items"] as const;

export default function TodayPage() {
  const t = useT(MY_WORK);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: KEY, queryFn: () => apiGet<MyWorkSummary>(TODAY_API), retry: false });
  const data = q.data;
  const { role } = useAdminIdentity();
  const tabs = useRoleTabs();   // the shell's source: the API's answer (view-as, a changed role) before the cookie
  const platform = usePlatformStatus(role, tabs, data, t("platformSource"));
  const peers = useTodayPeers(!!data);
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: KEY });
    if (platform.on) platform.refresh();
    if (data) void peers.refetch();
  };

  return (
    <PageFrame>
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={<HeaderActions data={data} fetching={q.isFetching} onRefresh={refresh} />}
      />
      <PolicyRewordLine data={data} />
      {q.isError && !data
        ? <ErrorState message={errorText(q.error) || t("loadError")} onRetry={refresh} />
        : <TodayList data={data} failed={q.isError} onRetry={refresh} platform={platform} peers={peers} />}
      <ClosedAutomaticallyLine data={data} />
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

/** AA-1434: may the signed-in person open this page (capabilities and the role's tabs)? The tabs come from
 *  useRoleTabs, the same source as the sidebar and the page gate, so a tile never links to a page the shell hides. */
function useCanOpen(): (path: string) => boolean {
  const { role } = useAdminIdentity();
  const tabs = useRoleTabs();
  return (path: string) => canSeePage(role, path, tabs);
}

/** The link of a row: a Booking page opens in a new tab, like every other link to Booking; a CIS page stays a
 *  client-side navigation. */
function RowLink({ href, children, ...rest }: KitLinkProps) {
  if (!href.startsWith(`${BOOKING_ADMIN_URL}/`)) return <Link href={href} {...rest}>{children}</Link>;
  return <a href={href} {...rest} target="_blank" rel="noopener noreferrer">{children}</a>;
}

/** AA-1390: the words of the Booking rows in the UI language. */
function useBookingWords(): PeerWords {
  const p = useT(PEER_MESSAGES);
  const t = useT(MY_WORK);
  return { label: (key) => p("row", p(key)), blocked: (state) => p(state), open: t("open") };
}

/** AA-1434: the writer's own queue. AA-1390: with nothing in it, it speaks for itself only: the kit's "All clear" would
 *  speak for the whole page, Booking too. After a failed refresh CIS is named as the source that did not answer. */
function OwnQueue({ rows, source, now }: { rows: NeedsRow[]; source: NeedsSource; now: number }) {
  const t = useT(MY_WORK);
  const p = useT(PEER_MESSAGES);
  if (source.state === "ok" && !rows.some(needsHasWork)) {
    return (
      <div data-testid="today-own-queue">
        <Section title={t("ownQueue")}><p style={{ ...note, margin: 0 }}>{p("nothingAssigned")}</p></Section>
      </div>
    );
  }
  return (
    <NeedsYouNow testId="today-own-queue" title={t("ownQueue")} rows={rows} now={now} linkAs={Link}
      sources={source.state === "ok" ? undefined : [source]} />
  );
}

/** The kit NeedsYouNow with the rows of the CIS summary, of the status page (lib/openItems.ts) and of Booking
 *  (lib/peerRows.ts); AA-1434: the writer's own queue first, in its own list. */
function TodayList({ data, failed, onRetry, platform, peers }: {
  data: MyWorkSummary | undefined; failed: boolean; onRetry: () => void; platform: PlatformStatus;
  peers: PeersRead & { refetch: () => unknown };
}) {
  const t = useT(MY_WORK);
  const words = useBookingWords();
  const canOpen = useCanOpen();
  const text: TodayText = {
    queueLabel: (key) => t(key as Parameters<typeof t>[0]),
    open: t("open"),
    alerts: t("alertsUnread"),
    tourSync: t("tourSync"),
    tourSyncUnproven: t("tourSyncUnproven"),
  };
  const own = hasOwnQueue(data, canOpen);
  const cis = todayRows(data, text, { statusSource: platform.on, canOpen, part: own ? "rest" : "all" });
  const rows = cis && [
    ...cis,
    ...platformRows(platform.data?.verdict, { label: t("platformNeedsYou"), open: t("open") }),
    ...bookingRows(peers, words),
  ];
  const source = cisSource(data, failed, onRetry);
  const sources = [
    source, ...(platform.source ? [platform.source] : []), ...bookingSource(peers, () => void peers.refetch()),
  ];
  const now = data ? Date.parse(data.generated_at) : 0;
  return (
    <div data-testid="today-list" style={{ display: "flex", flexDirection: "column", gap: SPACE.lg }}>
      {/* the smoke's ready marker: only once the summary answered, never on the loading skeleton */}
      {data && <span data-testid="today-ready" hidden />}
      {own && <OwnQueue rows={todayRows(data, text, { canOpen, part: "own" }) ?? []} source={source} now={now} />}
      <NeedsYouNow
        rows={rows}
        sources={sources}
        title={own ? t("everythingElse") : undefined}
        now={now}
        linkAs={RowLink}
        nextJob={nextJob(data, canOpen, t)}
      />
    </div>
  );
}

/** With nothing counted waiting: the biggest Keep an eye on queue, so an empty page still points at useful work. */
function nextJob(data: MyWorkSummary | undefined, canOpen: (path: string) => boolean,
  t: Translator<typeof MY_WORK.en>) {
  const watch = nextWatchTile(data, canOpen);
  if (!watch) return undefined;
  return { label: t("nextWatch", t(watch.key as Parameters<typeof t>[0]), watch.count ?? 0), href: watch.href! };
}

/** The deploy chip (tech lead), "Your job here" (the role guide), "Booking: My work" (content roles) and Refresh. */
function HeaderActions({ data, fetching, onRefresh }: {
  data: MyWorkSummary | undefined; fetching: boolean; onRefresh: () => void;
}) {
  const t = useT(MY_WORK);
  const role = useAdminIdentity().role;
  return (
    <span style={{ display: "inline-flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap" }}>
      <DeployChip data={data} />
      <RoleGuideLink data={data} />
      {can(role, "content.write") && (
        <a href={appPageUrl("booking", "/")} title={t("bookingLinkTitle")} data-testid="today-booking-link"
          style={headerLink}>
          {t("bookingLink")} <ExternalLink size={12} />
        </a>
      )}
      <Button variant="secondary" size="sm" onClick={onRefresh} disabled={fetching}>
        <RefreshCw size={13} /> {fetching ? t("refreshing") : t("refresh")}
      </Button>
    </span>
  );
}

/** "Your job here": the role guide at the signed-in person's section, in the UI language (AA-1392). */
function RoleGuideLink({ data }: { data: MyWorkSummary | undefined }) {
  const t = useT(MY_WORK);
  const role = useAdminIdentity().role;
  const doc = useLocalized({ en: ROLE_GUIDE, vi: ROLE_GUIDE_VI });
  if (!can(role, "docs.read")) return null;
  const section = roleGuideSection({
    businessOwner: hidesEngineering(data),
    admin: can(role, "settings.write"),
    contentWorker: can(role, "content.write"),
  });
  return (
    // A plain <a>, not next/link: the docs reader jumps to a #doc-<slug> heading on a page load only (a client
    // navigation opens the page at its top); the Today role guide e2e spec proves the landing.
    <a href={roleGuideHref(doc, section)} title={t("roleGuideLinkTitle")} data-testid="today-role-guide-link"
      data-section={section} style={headerLink}>
      <BookOpen size={12} /> {t("roleGuideLink")}
    </a>
  );
}

/** AA-1404: the writer's rewording line, "Tours to reword (animal interaction): N" (their own elephant-riding policy
 *  rows), linked to the Review Queue on those rows. */
function PolicyRewordLine({ data }: { data: MyWorkSummary | undefined }) {
  const t = useT(MY_WORK);
  const line = policyRewordLine(data);
  if (!line) return null;
  return (
    <p data-testid="today-policy-reword" style={{ ...note, margin: `0 0 ${SPACE.md}`, color: K.body }}
      title={t("policyRewordTitle")}>
      <Link href={line.href} style={{ color: K.accentDeep, fontWeight: 600 }}>{t("policyReword", line.count)}</Link>
      {line.late > 0 && <span style={{ color: K.danger }}>{t("policyRewordLate", line.late)}</span>}
    </p>
  );
}

/** AA-1409: the tech lead's one count line, the Review Queue rows the daily pass closed yesterday because a newer
 *  version of the tour is live (the backend sends it to administrators who are not the business owner only). */
function ClosedAutomaticallyLine({ data }: { data: MyWorkSummary | undefined }) {
  const t = useT(MY_WORK);
  const line = closedAutomaticallyLine(data);
  if (!line) return null;
  return (
    <p data-testid="today-closed-automatically" style={note} title={t("closedAutomaticallyTitle")}>
      <Link href={line.href} style={{ color: K.accentDeep }}>{t("closedAutomatically", line.count)}</Link>
    </p>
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

/** The header links (the role guide, Booking: My work). */
const headerLink: React.CSSProperties = {
  display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.small, fontWeight: 600,
  color: K.accentDeep, textDecoration: "none", whiteSpace: "nowrap", fontFamily: sans,
};
