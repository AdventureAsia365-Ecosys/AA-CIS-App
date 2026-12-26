"use client";
// app/admin/platform/audit/AuditLog.tsx
// AA-884 (S241 admin console GĐ8) — Platform › People & access › Audit log: who did what on CIS, from
// acp_shared.audit_log (append-only and hash-chained since CIS 248).
//
// API (backend api/routers/admin_platform_ops.py → services/platform_audit.py; audit.read = admin; BFF
// API_READ_RULES "platform"):
//   GET /api/admin/platform/audit?view&scope&q&action&since&until&cursor&limit — newest first, keyset cursor.
//     Filters run on the server; "Load older rows" follows next_cursor (no offset paging, no client filter).
//   GET /api/admin/platform/audit/verify — recomputes the hash chain (cached 60 s on the backend): the badge.
// AA-1311: the page opens on "Changes": the events themselves, in plain words (lib/auditEvents.ts; an unknown key shows
// as it is) with a link to the object. The raw request rows (staff.request, machine.request) come with "Everything", one
// click away. Every filter is in the URL (kit FilterBar). Scope "" (default) = staff and machine actions; "all" adds
// tenant and system rows.
//
// Rows a legacy password session wrote name the actor from the unverified x-admin-user-id header
// (details.auth = legacy_unverified); they carry a "Legacy" badge until the AA-816 cutover.
// Booking keeps its own trail; the header links to it (CIS never reads the booking schema).
// S243 — one paging mechanism: the keyset "Load older" button with a count (the table itself does not page,
// kit DataTable paginate={false}); a smaller page and compact two-line cards on a phone; the chain badge says the
// chain covers every row while the list is filtered; short filter placeholders; no internal codes in the copy.

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { ExternalLink, RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import {
  Badge,
  Button,
  DataTable,
  Drawer,
  ErrorState,
  K,
  PageHeader,
  RADIUS,
  apiGet,
  PHONE_QUERY,
  mono,
  sans,
  useFormat,
  useIsPhone,
  useT,
  type ColumnDef,
  type Tone, PageFrame,
  FilterBar, LinkButton, SegmentedControl, SPACE, TYPE, useLang, useUrlFilters,
} from "../../../_kit";
import { BOOKING_AUDIT_LOG_URL } from "@/lib/apps";
import { TenantName } from "../../_components/TenantSelect";
import {
  EMPTY_AUDIT_FILTERS,
  auditQuery,
  isLegacyUnverified,
  type AuditFilters,
  type AuditListResp,
  type AuditRow,
  type AuditVerifyResp,
} from "@/lib/platform";
import { AREAS, eventLabel, objectHref, objectKind } from "@/lib/auditEvents";
import { AUDIT } from "./messages";

const PAGE_LIMIT = 50;   // technical-constant: page size
const PHONE_PAGE_LIMIT = 25;   // technical-constant: page size on a phone

// Read when a page is fetched, not from the query key: crossing the 768 px breakpoint (rotation, or the first
// render before useIsPhone settles after hydration) must not drop the older pages already loaded.
function pageLimitNow(): number {
  return typeof window !== "undefined" && window.matchMedia?.(PHONE_QUERY).matches ? PHONE_PAGE_LIMIT : PAGE_LIMIT;
}

function statusTone(code: number | null): Tone {
  if (code == null) return "neutral";
  if (code < 300) return "success";
  if (code < 400) return "info";
  if (code < 500) return "warning";
  return "danger";
}

/** "admin:<uuid>" → "admin:9d8c7b6a…" (the full value is in the cell's tooltip and the drawer). */
function shortActor(actor: string | null): string {
  if (!actor) return "—";
  const m = /^(admin:)([0-9a-f]{8})-[0-9a-f-]{27}$/i.exec(actor);
  return m ? `${m[1]}${m[2]}…` : actor;
}

function actorLabel(r: AuditRow): string {
  return r.actor_name || r.actor_email || shortActor(r.actor);
}

/** The columns of the list: two on a phone, else one per fact; the request column only with the request rows. */
function useAuditColumns(phone: boolean, everything: boolean): ColumnDef<AuditRow, unknown>[] {
  const t = useT(AUDIT);
  const { formatDateTime } = useFormat();

  // Phone: two compact columns (the kit renders each row as a card: title + one line) instead of six label rows.
  const phoneColumns = useMemo<ColumnDef<AuditRow, unknown>[]>(() => [
    {
      id: "summary",
      accessorFn: (r) => `${r.action ?? ""} ${actorLabel(r)}`,
      header: t("colAction"),
      cell: (c) => <PhoneSummary r={c.row.original} />,
    },
    {
      id: "resource",
      accessorFn: (r) => `${r.resource_type ?? ""} ${r.resource_id ?? ""}`,
      header: t("colResource"),
      cell: (c) => everything && c.row.original.route ? <RequestCell r={c.row.original} /> : <ObjectCell r={c.row.original} />,
    },
  ], [t, everything]);

  const wideColumns = useMemo<ColumnDef<AuditRow, unknown>[]>(() => [
    {
      accessorKey: "created_at",
      header: t("colWhen"),
      cell: (c) => <span style={{ whiteSpace: "nowrap" }}>{formatDateTime(c.row.original.created_at)}</span>,
    },
    {
      id: "actor",
      accessorFn: (r) => `${actorLabel(r)} ${r.actor ?? ""}`,
      header: t("colWho"),
      cell: (c) => <ActorCell r={c.row.original} />,
    },
    {
      accessorKey: "action",
      header: t("colAction"),
      cell: (c) => <EventCell action={c.row.original.action} />,
    },
    {
      id: "resource",
      accessorFn: (r) => `${r.resource_type ?? ""} ${r.resource_id ?? ""}`,
      header: t("colResource"),
      cell: (c) => <ObjectCell r={c.row.original} />,
    },
    // An event has no HTTP request of its own: the column comes with the request rows.
    ...(everything ? [{
      id: "request",
      accessorFn: (r: AuditRow) => `${r.http_method ?? ""} ${r.route ?? ""}`,
      header: t("colRequest"),
      cell: (c: { row: { original: AuditRow } }) => <RequestCell r={c.row.original} />,
    }] : []),
    {
      accessorKey: "chain_seq",
      header: t("colChain"),
      cell: (c) => c.row.original.chain_seq == null
        ? <span style={{ color: K.muted }} title={t("preChainTitle")}>{t("preChain")}</span>
        : <span style={{ fontFamily: mono, fontSize: TYPE.caption }}>{c.row.original.chain_seq}</span>,
    },
  ], [t, formatDateTime, everything]);

  return phone ? phoneColumns : wideColumns;
}

export default function AuditLog() {
  const t = useT(AUDIT);
  const { filters, everything, narrowed, setEverything, clear } = useAuditFilters();
  const [openId, setOpenId] = useState<string | null>(null);
  const phone = useIsPhone();
  const limit = phone ? PHONE_PAGE_LIMIT : PAGE_LIMIT;

  const list = useInfiniteQuery({
    queryKey: ["platform-audit", filters],
    queryFn: ({ pageParam }) =>
      apiGet<AuditListResp>(`/api/admin/platform/audit?${auditQuery(filters, pageParam, pageLimitNow())}`),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    staleTime: 60_000,
  });
  const verify = useQuery({
    queryKey: ["platform-audit-verify"],
    queryFn: () => apiGet<AuditVerifyResp>("/api/admin/platform/audit/verify"),
    staleTime: 60_000,
  });

  const rows = useMemo(() => list.data?.pages.flatMap((p) => p.rows) ?? [], [list.data]);
  const open = rows.find((r) => r.id === openId) ?? null;

  const columns = useAuditColumns(phone, everything);

  // A broken or unread chain is news and comes first; a verified one is a note under the list.
  const chainAlarm = verify.isError || verify.data?.ok === false;
  const chain = (
    <ChainStatus verify={verify.data} loading={verify.isLoading} error={verify.error as Error | null}
      onRetry={() => verify.refetch()} filtered={narrowed || !everything || filters.scope !== "all"} />
  );

  return (
    <PageFrame>
      <PageHeader
        title={t("title")}
        description={
          <>
            {t("description")}{" "}
            <a href={BOOKING_AUDIT_LOG_URL} target="_blank" rel="noopener noreferrer"
              style={{ color: K.accentDeep, fontWeight: 600, whiteSpace: "nowrap", display: "inline-flex", alignItems: "center", gap: SPACE["2xs"] }}>
              {t("bookingAudit")} <ExternalLink size={11} />
            </a>
          </>
        }
        actions={
          <Button variant="secondary" size="sm" disabled={list.isFetching || verify.isFetching}
            onClick={() => { list.refetch(); verify.refetch(); }}>
            <RefreshCw size={13} /> {t("refresh")}
          </Button>
        }
      />

      {chainAlarm && chain}

      <div style={{ marginBottom: SPACE.md }}>
        <AuditFilterBar everything={everything} onEverything={setEverything} />
      </div>

      <ViewNote everything={everything} rows={rows} />

      {list.isError ? (
        <ErrorState message={(list.error as Error)?.message || t("loadError")} onRetry={() => list.refetch()} />
      ) : (
        <DataTable<AuditRow>
          // Its own search box would only look through the rows already loaded: the FilterBar asks the server.
          searchable={false}
          caption={t("title")}
          tableId="platform-audit"
          data={rows}
          columns={columns}
          getRowId={(r) => r.id}
          loading={list.isLoading}
          paginate={false}
          // The kit exports the visible columns; on a phone those are the two summary cards (actor, time and chain
          // number live inside a cell), so the CSV is offered on the desktop column set only.
          enableCsv={!phone}
          csvFilename="cis-audit-log.csv"
          emptyTitle={t("emptyTitle")}
          emptyDescription={t("emptyNone")}
          filtered={narrowed}
          onClearFilters={clear}
          onRowClick={(r) => setOpenId(r.id)}
          tableMinWidth={980}
        />
      )}

      {!list.isError && rows.length > 0 && (
        <OlderRows shown={rows.length} limit={limit} hasMore={list.hasNextPage} loading={list.isFetchingNextPage}
          onMore={() => void list.fetchNextPage()} />
      )}

      {!chainAlarm && <div style={{ marginTop: SPACE.lg }}>{chain}</div>}

      <AuditDrawer row={open} onClose={() => setOpenId(null)} />
    </PageFrame>
  );
}

/** What the view leaves out, and what a Legacy badge means once a row carries one. */
function ViewNote({ everything, rows }: { everything: boolean; rows: AuditRow[] }) {
  const t = useT(AUDIT);
  return (
    <div style={{ fontSize: TYPE.caption, color: K.muted, margin: `0 0 ${SPACE.sm}`, fontFamily: sans, lineHeight: 1.5 }}>
      {everything ? t("everythingNote") : t("changesNote")}
      {rows.some((r) => isLegacyUnverified(r.details)) && (
        <> {t("legacyA")} <Badge tone="warning" dot={false}>{t("legacy")}</Badge> {t("legacyNote")}</>
      )}
    </div>
  );
}

/** The one paging mechanism: how many rows are shown and the button that asks the server for the next page. */
function OlderRows({ shown, limit, hasMore, loading, onMore }: {
  shown: number; limit: number; hasMore: boolean; loading: boolean; onMore: () => void;
}) {
  const t = useT(AUDIT);
  return (
    <div data-testid="platform-audit-more" style={{
      display: "flex", justifyContent: "center", alignItems: "center", gap: SPACE.md, flexWrap: "wrap", marginTop: SPACE.md,
      fontSize: TYPE.caption, color: K.muted, fontFamily: sans,
    }}>
      <span>
        {t("showing", shown.toLocaleString("en-US"), shown)}
        {hasMore ? "" : t("allOfThem")}.
      </span>
      {hasMore && (
        <Button variant="secondary" size="sm" onClick={onMore} disabled={loading}>
          {loading ? t("loading") : t("loadOlder", limit)}
        </Button>
      )}
    </div>
  );
}

// ── chain status ────────────────────────────────────────────────────────────────────────────

function ChainStatus({ verify, loading, error, onRetry, filtered }: {
  verify: AuditVerifyResp | undefined;
  loading: boolean;
  error: Error | null;
  onRetry: () => void;
  /** the list below shows a subset (scope or filters): say that the chain covers every row */
  filtered: boolean;
}) {
  const t = useT(AUDIT);
  const { formatDateTime } = useFormat();
  let tone: Tone = "neutral";
  let label = t("checking");
  let icon = <ShieldCheck size={15} />;
  let detail: React.ReactNode = null;
  if (error && !verify) {
    tone = "danger";
    label = t("checkFailed");
    icon = <ShieldAlert size={15} />;
    detail = (
      <>
        {error.message}{" "}
        <LinkButton onClick={onRetry} style={{ fontSize: TYPE.small }}>{t("retry")}</LinkButton>
      </>
    );
  } else if (verify) {
    if (verify.ok) {
      tone = "success";
      label = t("verified");
      detail = verify.checked
        ? t("covers", verify.checked.toLocaleString("en-US"), verify.checked, String(verify.last_seq)) +
          (filtered ? t("filteredNote") : "")
        : t("noChained");
    } else {
      tone = "danger";
      label = t("broken");
      icon = <ShieldAlert size={15} />;
      detail = `${verify.first_bad_seq != null ? t("atSeq", verify.first_bad_seq) : ""}${verify.problem ?? t("unknownProblem")}.`;
    }
  } else if (!loading) {
    label = t("notChecked");
  }
  return (
    <section data-testid="platform-audit-chain" style={{
      background: K.card, border: `1px solid ${tone === "danger" ? K.dangerBorder : K.line}`, borderRadius: RADIUS.lg,
      padding: `${SPACE.sm} ${SPACE.md}`, marginBottom: SPACE.md, fontFamily: sans, fontSize: TYPE.small, color: K.ink,
      display: "flex", flexDirection: "column", gap: SPACE.xs,
    }}>
      <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap" }}>
        <span style={{ display: "inline-flex", color: tone === "danger" ? K.danger : tone === "success" ? K.success : K.muted }}>{icon}</span>
        <span style={{ fontWeight: 600 }}>{t("hashChain")}</span>
        <Badge tone={tone}>{label}</Badge>
        {verify?.verified_at && (
          <span style={{ fontSize: TYPE.caption, color: K.muted }}>
            {t("checkedAt", formatDateTime(verify.verified_at))}{verify._cached ? t("cached") : ""}
          </span>
        )}
      </div>
      {detail && <div style={{ fontSize: TYPE.small, color: tone === "danger" ? K.danger : K.body }}>{detail}</div>}
      {verify && (
        <div style={{ fontSize: TYPE.caption, color: K.muted, lineHeight: 1.5 }}>
          {t("predate", verify.pre_chain_rows.toLocaleString("en-US"), verify.pre_chain_rows)}
          {verify.chain_boundary ? t("started", formatDateTime(verify.chain_boundary)) : ""}.
          {verify.unchained_after_genesis > 0 && t("unchained", verify.unchained_after_genesis)}
          {" "}{t("bypass")}
        </div>
      )}
    </section>
  );
}

// ── filters ─────────────────────────────────────────────────────────────────────────────────

/** The filters as the URL holds them, and the one-click switch between changes and everything. */
function useAuditFilters() {
  const { get, set, setMany } = useUrlFilters();
  const filters: AuditFilters = {
    view: get("view"), scope: get("scope"), q: get("q"), action: get("action"), since: get("since"), until: get("until"),
  };
  return {
    filters,
    everything: filters.view === "all",
    // Something hides rows beyond the two views (the view itself is not a filter to clear).
    narrowed: [filters.q, filters.action, filters.since, filters.until].some(Boolean),
    setEverything: (on: boolean) => set("view", on ? "all" : null),
    clear: () => setMany(Object.fromEntries(Object.keys(EMPTY_AUDIT_FILTERS).filter((k) => k !== "view").map((k) => [k, null]))),
  };
}

function AuditFilterBar({ everything, onEverything }: { everything: boolean; onEverything: (on: boolean) => void }) {
  const t = useT(AUDIT);
  return (
    <FilterBar
      testId="platform-audit-filters"
      search={{ placeholder: t("search") }}
      selects={[
        { key: "action", label: t("area"), allLabel: t("allAreas"),
          options: AREAS.map((a) => ({ value: a.value, label: t(a.key) })), width: 180 },
        { key: "scope", label: t("scope"), allLabel: t("scopeStaff"),
          options: [{ value: "all", label: t("scopeAll") }], width: 180 },
      ]}
      dateRange={{ fromKey: "since", toKey: "until", label: t("days") }}
      // In the tools slot, not the filter sheet: on a phone too, everything is one click away.
      tools={
        <SegmentedControl<"changes" | "all"> label={t("view")} size="sm" testId="platform-audit-view"
          value={everything ? "all" : "changes"} onChange={(v) => onEverything(v === "all")}
          options={[{ value: "changes", label: t("viewChanges") }, { value: "all", label: t("viewAll") }]} />
      }
    />
  );
}

// ── cells + drawer ──────────────────────────────────────────────────────────────────────────

function ActorCell({ r }: { r: AuditRow }) {
  const t = useT(AUDIT);
  const named = r.actor_name || r.actor_email;
  return (
    <span style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], minWidth: 0 }}>
      <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, flexWrap: "wrap" }}>
        <span style={{ fontWeight: 600, color: K.ink }} title={r.actor ?? undefined}>{actorLabel(r)}</span>
        {r.actor_type === "machine" && <Badge tone="info" dot={false}>{t("machine")}</Badge>}
        {isLegacyUnverified(r.details) && <Badge tone="warning" dot={false}>{t("legacy")}</Badge>}
      </span>
      {named && r.actor && (
        <span title={r.actor} style={{ fontSize: TYPE.caption, color: K.muted, fontFamily: mono, whiteSpace: "nowrap" }}>{shortActor(r.actor)}</span>
      )}
    </span>
  );
}

/** What happened in plain words; an event the page does not know shows its raw key. */
function EventCell({ action }: { action: string | null }) {
  const label = eventLabel(action, useLang());
  if (!label) return <span style={{ fontFamily: mono, fontSize: TYPE.caption, overflowWrap: "anywhere" }}>{action ?? "—"}</span>;
  return <span title={action ?? undefined} style={{ fontWeight: 600, color: K.ink }}>{label}</span>;
}

const oneLine: React.CSSProperties = {
  display: "inline-block", maxWidth: 260, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
  verticalAlign: "bottom",
};

/** The object of a row: its kind, and a link to its admin page when it has one. */
function ObjectCell({ r }: { r: AuditRow }) {
  if (!r.resource_type && !r.resource_id) return <span style={{ color: K.muted }}>—</span>;
  const href = objectHref(r);
  const id = r.resource_type === "tenant" && r.resource_id ? <TenantName id={r.resource_id} /> : r.resource_id;
  return (
    <span style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], minWidth: 0, fontSize: TYPE.caption }}>
      <span style={{ color: K.muted }}>{objectKind(r.resource_type)}</span>
      {href
        ? <Link href={href} title={r.resource_id ?? undefined} onClick={(e) => e.stopPropagation()}
          style={{ ...oneLine, color: K.accentDeep, fontWeight: 600 }}>{id}</Link>
        : r.resource_id && <span title={r.resource_id} style={oneLine}>{id}</span>}
    </span>
  );
}

/** Phone card title: action, who and when on two short lines. */
function PhoneSummary({ r }: { r: AuditRow }) {
  const t = useT(AUDIT);
  const { formatDateTime } = useFormat();
  return (
    <span style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"], minWidth: 0 }}>
      <EventCell action={r.action} />
      <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, flexWrap: "wrap", fontSize: TYPE.caption, fontWeight: 400, color: K.muted }}>
        <span style={{ color: K.ink, fontWeight: 600 }}>{actorLabel(r)}</span>
        {r.actor_type === "machine" && <Badge tone="info" dot={false}>{t("machine")}</Badge>}
        {isLegacyUnverified(r.details) && <Badge tone="warning" dot={false}>{t("legacy")}</Badge>}
        <span>{formatDateTime(r.created_at)}</span>
        {r.chain_seq != null && <span style={{ fontFamily: mono }}>#{r.chain_seq}</span>}
      </span>
    </span>
  );
}

function RequestCell({ r }: { r: AuditRow }) {
  if (!r.http_method && !r.route) return <span style={{ color: K.muted }}>—</span>;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, flexWrap: "wrap", minWidth: 0 }}>
      {r.http_method && <span style={{ fontFamily: mono, fontSize: TYPE.caption, fontWeight: 600, color: K.ink2 }}>{r.http_method}</span>}
      {r.route && (
        <span title={r.route} style={{
          fontFamily: mono, fontSize: TYPE.caption, color: K.body, maxWidth: 240, overflow: "hidden",
          textOverflow: "ellipsis", whiteSpace: "nowrap",
        }}>{r.route}</span>
      )}
      {r.status != null && <Badge tone={statusTone(r.status)} dot={false}>{r.status}</Badge>}
    </span>
  );
}

function AuditDrawer({ row, onClose }: { row: AuditRow | null; onClose: () => void }) {
  const t = useT(AUDIT);
  const { formatDateTime } = useFormat();
  return (
    <Drawer open={!!row} onClose={onClose} title={row ? <EventCell action={row.action} /> : t("auditRow")}>
      {row && (
        <div data-testid="platform-audit-detail" style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, fontFamily: sans }}>
          <dl style={{ display: "grid", gridTemplateColumns: "max-content minmax(0, 1fr)", gap: `${SPACE.sm} ${SPACE.lg}`, margin: 0, fontSize: TYPE.small }}>
            <DField label={t("colWhen")} value={formatDateTime(row.created_at)} />
            <DField label={t("colWho")} value={<ActorCell r={row} />} />
            <DField label={t("fActor")} value={row.actor ? <code style={codeStyle}>{row.actor}</code> : "—"} />
            <DField label={t("fActorType")} value={row.actor_type ?? "—"} />
            <DField label={t("colAction")} value={<code style={codeStyle}>{row.action ?? "—"}</code>} />
            <DField label={t("fMethod")} value={row.http_method ?? "—"} />
            <DField label={t("fRoute")} value={row.route ? <code style={codeStyle}>{row.route}</code> : "—"} />
            <DField label={t("fStatus")} value={row.status ?? "—"} />
            <DField label={t("colResource")} value={<ObjectCell r={row} />} />
            <DField label={t("fTenant")} value={row.tenant_id ? (
              <><TenantName id={row.tenant_id} /> <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.muted }}>{row.tenant_id}</span></>
            ) : "—"} />
            <DField label={t("colChain")} value={row.chain_seq ?? t("preChainLong")} />
            <DField label={t("fRowHash")} value={row.row_hash ? <code style={codeStyle}>{row.row_hash}</code> : "—"} />
            <DField label={t("fRowId")} value={<code style={codeStyle}>{row.id}</code>} />
          </dl>
          <div>
            <div style={{ fontSize: TYPE.caption, color: K.muted, marginBottom: SPACE.xs }}>{t("details")}</div>
            <pre style={{
              margin: 0, padding: `${SPACE.sm} ${SPACE.md}`, background: K.bg, border: `1px solid ${K.line}`, borderRadius: RADIUS.md,
              fontFamily: mono, fontSize: TYPE.caption, color: K.ink2, whiteSpace: "pre-wrap", overflowWrap: "anywhere",
              maxHeight: 360, overflowY: "auto",
            }}>
              {row.details == null ? "—" : JSON.stringify(row.details, null, 2)}
            </pre>
          </div>
        </div>
      )}
    </Drawer>
  );
}

const codeStyle: React.CSSProperties = { fontFamily: mono, fontSize: TYPE.caption, overflowWrap: "anywhere" };

function DField({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <>
      <dt style={{ color: K.muted }}>{label}</dt>
      <dd style={{ margin: 0, minWidth: 0, overflowWrap: "anywhere", color: K.ink }}>{value}</dd>
    </>
  );
}
