"use client";
// app/admin/review/page.tsx — HITL review queue (AA-234 Part C / AA-241).
// AA-662 PR 2: migrated to the UI kit (DataTable, Drawer, Modal, Toast, StatusBadge) and
// react-query. AA-719: multi-select bulk regenerate + non-blocking regenerate (modal closes
// immediately, the row shows "regenerating", react-query polls the queue until jobs land).
//
// Lifecycle unchanged: edit → PATCH (sets human_edited, resets revalidate_passed=NULL) → POST
// revalidate (202 + job) → poll → Approve gated on revalidate_passed===true. AA-1376 (S305 UX rework): a row opens
// the review as its own full-width page, /admin/review/[id] (ReviewWorkspace.tsx), instead of a 760 px drawer; the
// data layer is reviewApi.ts, the field/severity model reviewModel.ts.
// AA-1049: a filter and a badge for the elephant-riding policy reviews (a person reviews the tour before it is on sale);
// their Approve follows the server's `policy_review.approvable`.
// AA-916 WM-07: Reject and Dismiss open a small confirm (ReasonActionModal.tsx) with the reason chip preselected
// from the row's failure codes; Regenerate carries the chip too (RegenerateModal.tsx).
// AA-1368: each pending row has a reviewer and a due date (Reviewer column, filter, Assign selected / Assign
// unassigned: AssignModal.tsx); Approve is the reviewer's "sell", Reject with a note the "fix".

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, CheckCircle, Filter, RotateCcw, UserCheck, X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useMemo, useState } from "react";
import {
  K, mono, sans,
  Button,
  Badge,
  type ColumnDef,
  DataTable,
  PageHeader,
  StatusBadge,
  ToastProvider,
  useAdminIdentity,
  useToast, PageFrame,
  useLang,
  useT,
  Select,
  IconButton, SPACE, TYPE, space,
} from "../../_kit";
import { M } from "./messages";
import { can } from "@/lib/rbac";
import { RegenerateModal } from "./RegenerateModal";
import { ReasonActionModal, type ReasonAction } from "./ReasonActionModal";
import { ApproverWait, AssignModal, ReviewerCell, toastAssigned, type AssignTarget } from "./AssignModal";
import { useContentPublishMode } from "../../_kit/useSessionAccess";
import { modeRefusal } from "@/lib/publishRefusal";
import { AssignControls } from "./AssignControls";
import { PolicyCell, RewordedCopyNote } from "./PolicyPassages";
import { assignForStatus, closedForStatus, closedFromSearch, queueEmpty, statusFromSearch, wouldPublishFromSearch,
} from "@/lib/reviewPolicy";
import { ApproveWouldPublish, WouldPublishBadge, WouldPublishFilter } from "./WouldPublish";
import { A } from "./assign.messages";
import type { ReasonCode } from "@/lib/writingReasons";
import {
  approveReview,
  reopenReview,
  dismissReview,
  fetchReviewQueue,
  rejectReview,
} from "./reviewApi";
import {
  SEV_STYLE,
  codeSeverity,
  mapRow,
  BLOCK_STYLE,
  NO_POLICY_FILTER,
  POLICY_FILTER,
  reviewLinkFromSearch,
  type ReviewItem,
} from "./reviewModel";
import { reviewLevel, scoreFilterNumbers } from "@/lib/qualityThresholds";
import { usePassLine, useScoreBands } from "../_components/useQualityThresholds";

// AA-1217 (S300 audit P0-07): no reviewer-name prompt on load any more. The admin BFF sets the reviewer handle of the
// audit trail from the verified staff identity (app/api/admin/[...path]/route.ts, lib/reviewerHandle.ts).

// ── Reason chips (color-coded by failure nature) ──────────────────────────────
function ReasonChips({ codes }: { codes: string[] }) {
  if (!codes.length) return <span style={{ fontSize: TYPE.caption, color: K.muted2 }}>—</span>;
  const shown = codes.slice(0, 3);
  const extra = codes.length - shown.length;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs, alignItems: "center" }}>
      {shown.map((c, i) => {
        const s = SEV_STYLE[codeSeverity(c)];
        return (
          <span
            key={i}
            title={c}
            style={{
              fontSize: TYPE.caption,
              fontWeight: 600,
              padding: `${SPACE["2xs"]} ${SPACE.sm}`,
              borderRadius: 20,
              background: s.bg,
              color: s.color,
              border: `1px solid ${s.border}`,
              whiteSpace: "nowrap",
            }}
          >
            {c}
          </span>
        );
      })}
      {extra > 0 && <span style={{ fontSize: TYPE.caption, color: K.muted }}>+{extra}</span>}
    </div>
  );
}

const selectStyle: React.CSSProperties = {
  padding: `${SPACE.sm} ${SPACE.md}`,
  background: K.card,
  border: `1px solid ${K.line}`,
  borderRadius: 8,
  color: K.body,
  fontSize: TYPE.small,
  fontFamily: sans,
  cursor: "pointer",
  outline: "none",
  // S248 AA-760 — a <select> sizes itself to its longest option ("7.0+ (held for another reason)",
  // a long country facet); cap it to the row so it can never push the toolbar past a phone screen.
  maxWidth: "100%",
  minWidth: 0,
};

/** The caption under the row count, per status filter (message keys of ./messages). */
const STATUS_LABEL: Record<string, "statusApproved" | "statusRejected" | "statusPending" | "statusDismissed"> = {
  approved: "statusApproved", rejected: "statusRejected", pending: "statusPending", dismissed: "statusDismissed",
};

/** AA-1409: the banner of the "closed automatically" view a Today link opened (nothing for "all"). */
function ClosedBanner({ closed, onClear }: { closed: string; onClear: () => void }) {
  const t = useT(M);
  if (closed === "all") return null;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, marginBottom: SPACE.lg,
      padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: 8, background: K.accentTint, border: `1px solid ${K.accent}`,
      fontSize: TYPE.caption, color: K.ink }} data-testid="review-closed-auto-banner">
      <Filter size={13} style={{ color: K.accentDeep }} />
      <span>{closed === "yesterday" ? t("showingClosedYesterday") : t("showingClosedAuto")}</span>
      <Button size="sm" variant="ghost" onClick={onClear} style={{ marginLeft: "auto" }}>
        <X size={12} /> {t("clearFilter")}
      </Button>
    </div>
  );
}

/** What a link asked for (?policy=, ?tour_id=; AA-1409 ?status=, ?closed=): the queue's starting filters. */
interface ReviewLink { policy: string; tourId: string | null; assign: string; status: string; closed: string;
  wouldPublish: boolean }   // AA-1410: ?would_publish=1 (Today's "Decided for you")

/** Dismiss, hidden (AA-1407) on a row held for approval for a role whose approval goes to someone else. */
function DismissButton({ hidden, disabled, title, label, onClick }: {
  hidden: boolean; disabled?: boolean; title: string; label: string; onClick: () => void;
}) {
  if (hidden) return null;
  return <IconButton size="sm" onClick={onClick} disabled={disabled} title={title} label={label}><Ban size={13} /></IconButton>;
}

/** Approve (in the one-line button row), or nothing there when (AA-1407) the session's approval goes to someone else:
 *  the note saying who the row waits for then sits on its own wrapping line under the row (S312: inside the
 *  non-wrapping row it ran past the table's right edge at 1440). */
function ApproveButton({ refused, ok, busy, label, onApprove }: {
  refused: boolean; ok: boolean; busy?: boolean; label: string; onApprove: () => void;
}) {
  if (refused) return null;
  return <Button variant={ok ? "primary" : "ghost"} size="sm" disabled={!ok || busy} onClick={onApprove}>{label}</Button>;
}

/** The queue's empty state in the page's language (lib/reviewPolicy queueEmpty picks the message). */
function useQueueEmpty(assign: string, f: Parameters<typeof queueEmpty>[1]): { title: string; body: string } {
  const t = useT(M);
  const ta = useT(A);
  const e = queueEmpty(assign, f);
  return e.from === "assign" ? { title: ta(e.title), body: ta(e.body) } : { title: t(e.title), body: t(e.body) };
}

function ReviewQueueInner({ link }: { link: ReviewLink }) {
  const bands = useScoreBands();
  const passLine = usePassLine();
  const filterNums = scoreFilterNumbers(bands, passLine);
  const toast = useToast();
  const t = useT(M);
  const ta = useT(A);
  const lang = useLang();
  const qc = useQueryClient();
  // AA-878 — the read-only viewer sees the queue and the editor, without the actions (the BFF and the
  // backend refuse its writes anyway).
  const { role, userName } = useAdminIdentity();
  const canAct = can(role, "review.act");
  // AA-1407: the session's publish mode (GET /admin/session): a role whose approval goes to someone else sees who the
  // row waits for instead of Approve, and never Dismiss on a row held for approval (both refused by the API)
  const publishMode = useContentPublishMode();
  const approveRefused = modeRefusal(publishMode) !== null;
  const holdsForApproval = publishMode === "approval_required";
  const dismissHidden = useCallback((item: ReviewItem) => holdsForApproval && item.heldForApproval,
    [holdsForApproval]);
  // AA-1409: Reopen of a row the daily pass closed is an administrator's (the API checks settings.write)
  const canReopen = can(role, "settings.write");

  const [filterStatus, setFilterStatusRaw] = useState(link.status);
  // AA-1409: ?closed=auto|yesterday from Today's "Closed automatically yesterday" line; cleared with its banner
  const [filterClosed, setFilterClosed] = useState(link.closed);
  const [filterCountry, setCountryRaw] = useState("all");
  const [filterScore, setScoreRaw] = useState("all");
  // AA-1190: a link may open the queue filtered by policy (?policy=none from My work's "ready to review" tile,
  // ?policy=elephant_riding from "Held by policy"). The link comes from useSearchParams (ReviewQueueFromUrl below).
  const [filterPolicy, setPolicyRaw] = useState(link.policy);
  // AA-1368: the reviewer filter (all | me | none | late | today); ?assignee=me from My work's "assigned to you"
  const [filterAssign, setAssignRaw] = useState(link.assign);
  const [filterWouldPublish, setWouldPublishRaw] = useState(link.wouldPublish);   // AA-1410
  // AA-739: server-side paging. Any filter change goes back to the first page.
  const [pageIndex, setPageIndex] = useState(0);
  const [pageSize, setPageSize] = useState(25);
  // AA-1368: Late / Due today belong to the pending status; another status puts the reviewer filter back to "all"
  const setFilterStatus = (v: string) => {
    setFilterStatusRaw(v);
    setAssignRaw((a) => assignForStatus(v, a));
    setFilterClosed((c) => closedForStatus(v, c));
    setPageIndex(0);
  };
  const setCountry = (v: string) => { setCountryRaw(v); setPageIndex(0); };
  const setScore = (v: string) => { setScoreRaw(v); setPageIndex(0); };
  const setPolicy = (v: string) => { setPolicyRaw(v); setPageIndex(0); };
  const setAssign = (v: string) => { setAssignRaw(v); setPageIndex(0); };
  const setWouldPublish = (v: boolean) => { setWouldPublishRaw(v); setPageIndex(0); };
  const [assignTarget, setAssignTarget] = useState<AssignTarget | null>(null);
  const [clearOnAssign, setClearOnAssign] = useState<(() => void) | null>(null);
  // Deep-link ?tour_id= from Master Content ("N failed" badge), from the same link.
  const [tourFilter, setTourFilter] = useState<string | null>(link.tourId);
  const empty = useQueueEmpty(filterAssign, { wouldPublish: filterWouldPublish, country: filterCountry,
    score: filterScore, policy: filterPolicy, tourId: tourFilter, closed: filterClosed });
  const router = useRouter();
  const [regenItems, setRegenItems] = useState<ReviewItem[]>([]);
  // AA-916 — the Reject / Dismiss waiting for its reason chip
  const [reasonAction, setReasonAction] = useState<{ action: ReasonAction; item: ReviewItem } | null>(null);
  // review ids whose regenerate job is in flight (client-only flag → poll + spinner)
  const [regenerating, setRegenerating] = useState<Set<string>>(new Set());
  // ── Query: the review queue for the selected status ──
  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ["review-queue", filterStatus, filterCountry, filterScore, filterPolicy, filterAssign, tourFilter, filterClosed,
      filterWouldPublish, pageIndex, pageSize],
    queryFn: () =>
      fetchReviewQueue({
        status: filterStatus,
        page: pageIndex + 1,
        pageSize,
        country: filterCountry,
        score: filterScore,
        tourId: tourFilter,
        policy: filterPolicy,
        assign: filterAssign,
        closed: filterClosed,
        wouldPublish: filterWouldPublish,
      }),
    placeholderData: (prev) => prev, // keep the current page visible while the next one loads
    // Poll while any row we kicked off is still present in the queue (AA-719). Reading the live
    // result here (not derived state) keeps this self-stopping without an effect: once every
    // regenerating row has left the queue, the interval returns false and polling stops.
    refetchInterval: (query) => {
      if (regenerating.size === 0) return false;
      const rows = query.state.data?.data ?? [];
      const present = new Set(rows.map((r) => String(r.id)));
      return [...regenerating].some((id) => present.has(id)) ? 5000 : false;
    },
  });

  const baseItems: ReviewItem[] = useMemo(
    () => (data?.data || []).map((r) =>
      mapRow(r, { untitledTour: t("untitledTour"), unknownCountry: t("unknownCountry"), lang })),
    [data, t, lang],
  );

  // A regenerate flag is only "active" while its row is still in the loaded list. When the row
  // leaves (published on success, or superseded), it drops out of this derived set on its own —
  // no effect/setState needed (React Compiler forbids setState-in-effect, AGENTS.md).
  const activeRegenerating = useMemo(() => {
    if (regenerating.size === 0) return regenerating;
    const present = new Set(baseItems.map((i) => i.id));
    const next = new Set<string>();
    for (const id of regenerating) if (present.has(id)) next.add(id);
    return next;
  }, [baseItems, regenerating]);

  const items: ReviewItem[] = useMemo(
    () => baseItems.map((r) => (activeRegenerating.has(r.id) ? { ...r, regenerating: true } : r)),
    [baseItems, activeRegenerating],
  );

  const total = data?.pagination?.total ?? items.length;

  // Derive the deep-link banner name from the loaded rows (no state, no effect).
  const tourFilterName = useMemo(() => {
    if (!tourFilter) return null;
    return items.find((i) => String(i.raw.tour_id) === tourFilter)?.name ?? null;
  }, [tourFilter, items]);

  // ── Mutations ──
  const invalidate = () => qc.invalidateQueries({ queryKey: ["review-queue"] });

  const approveM = useMutation({
    mutationFn: approveReview,
    onSuccess: () => {
      toast.success(t("approved"));
      invalidate();
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : t("approveFailed")),
  });
  const rejectM = useMutation({
    mutationFn: ({ id, reason, note }: { id: string; reason: ReasonCode; note?: string }) => rejectReview(id, reason, note),
    onSuccess: () => {
      toast.success(t("rejected"));
      setReasonAction(null);
      invalidate();
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : t("rejectFailed")),
  });
  const reopenM = useMutation({
    mutationFn: reopenReview,
    onSuccess: () => {
      toast.success(t("reopened"));
      invalidate();
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : t("reopenFailed")),
  });
  const dismissM = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: ReasonCode }) => dismissReview(id, reason),
    onSuccess: () => {
      toast.success(t("dismissed"));
      setReasonAction(null);
      invalidate();
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : t("dismissFailed")),
  });

  // ── Filters run on the server (AA-739); the country list comes from the server facets, so it
  // lists every country in this status, not only the ones on the loaded page. ──
  const countries = data?.facets?.countries ?? [];
  const policyCount = data?.facets?.policy_reviews ?? 0;
  const filtered = items;

  // ── Columns ──
  const canApprove = useCallback((item: ReviewItem) => {
    // AA-1404: reworded in an edited copy: Approve would put the riding back on sale (the server refuses it too)
    if (item.rewordedCopy) return false;
    // AA-1049: an elephant-riding policy review is approvable when the server says so (the held Master's own version,
    // or a version that passes the approve gate with the policy as its only hold).
    if (item.policyReview && !item.human_edited) return item.policyReview.approvable;
    const failCount = (item.raw.failures || []).length;
    return item.human_edited
      ? item.revalidate_passed === true
      : passLine != null && item.score >= passLine && failCount === 0;
  }, [passLine]);

  const columns = useMemo<ColumnDef<ReviewItem, unknown>[]>(
    () => [
      {
        accessorKey: "name",
        header: t("colTour"),
        cell: (c) => (
          <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, maxWidth: 180 }}>
            <span
              title={c.row.original.name}
              style={{
                fontWeight: 600,
                color: K.ink,
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {c.row.original.name}
            </span>
            {c.row.original.human_edited && <Badge tone="neutral">{t("edited")}</Badge>}
          </div>
        ),
      },
      { accessorKey: "country", header: t("colCountry"), cell: (c) => <span style={{ color: K.muted }}>{c.row.original.country}</span> },
      {
        accessorKey: "version_num",
        header: t("colVersion"),
        cell: (c) =>
          c.row.original.version_num != null ? (
            <Badge tone="info">v{c.row.original.version_num}</Badge>
          ) : (
            <span style={{ color: K.muted2 }}>—</span>
          ),
      },
      {
        accessorKey: "created_at_ms",
        header: t("colWritten"),
        cell: (c) => <span style={{ color: K.muted, fontSize: TYPE.caption }}>{c.row.original.date || "—"}</span>,
      },
      {
        accessorKey: "score",
        header: t("colScore"),
        cell: (c) => {
          const s = c.row.original.score;
          const kind = c.row.original.block?.kind;
          // AA-739: a high score on a blocked row is not the story — show it quietly so the
          // block reason in the next column reads as the headline.
          if (kind === "hard" || kind === "needs_human") {
            return (
              <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.muted2 }} title={t("scoreNotWhy")}>
                {s.toFixed(1)}
              </span>
            );
          }
          const level = reviewLevel(s, bands);
          const col = level === "ok" ? K.success : level === "low" ? K.amber : level === "critical" ? K.danger : K.muted2;
          return (
            <span style={{ fontFamily: mono, fontWeight: 700, fontSize: TYPE.body, color: col }}>
              {s.toFixed(1)}
            </span>
          );
        },
      },
      {
        id: "reasons",
        header: t("colReasons"),
        enableSorting: false,
        cell: (c) => {
          if (c.row.original.regenerating) return <StatusBadge status="regenerating" />;
          const b = c.row.original.block;
          const pr = c.row.original.policyReview;
          return (
            <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, alignItems: "flex-start" }}>
              {c.row.original.closedAutomatically && (
                <span title={t("closedAutoTitle")}><Badge tone="neutral">{t("closedAutoLabel")}</Badge></span>
              )}
              <WouldPublishBadge on={c.row.original.wouldPublish} />
              {pr && <PolicyCell pr={pr} pending={c.row.original.raw?.review_status === "pending"} />}
              <RewordedCopyNote rc={c.row.original.rewordedCopy} />
              {b && (
                <span
                  style={{
                    fontSize: TYPE.caption,
                    fontWeight: 700,
                    padding: `${SPACE["2xs"]} ${SPACE.sm}`,
                    borderRadius: 6,
                    background: BLOCK_STYLE[b.kind].bg,
                    color: BLOCK_STYLE[b.kind].color,
                    border: `1px solid ${BLOCK_STYLE[b.kind].border}`,
                    maxWidth: 360,
                  }}
                >
                  {b.label}
                </span>
              )}
              <ReasonChips codes={c.row.original.codes} />
              {/* AA-728 — when Regenerate cannot fix this row, tell the reviewer what to do. */}
              {!c.row.original.retryable && c.row.original.hint && (
                <span style={{ fontSize: TYPE.caption, color: K.muted, lineHeight: 1.4, maxWidth: 360 }}>
                  {c.row.original.hint}
                </span>
              )}
            </div>
          );
        },
      },
      {
        id: "reviewer",
        header: ta("colReviewer"),
        enableSorting: false,
        // AA-1404: an unassigned pending policy review says it waits for a writer to reword it, not "Unassigned"
        cell: (c) => <ReviewerCell a={c.row.original.assignment}
          policy={!!c.row.original.policyReview && c.row.original.raw?.review_status === "pending"} />,
      },
      {
        id: "actions",
        header: t("colActions"),
        enableSorting: false,
        enableHiding: false,
        cell: (c) => {
          const item = c.row.original;
          const ok = canApprove(item);
          const busy = item.regenerating;
          if (item.closedAutomatically && item.raw?.review_status === "dismissed") {
            // AA-1409: a row the daily pass closed: only Reopen (administrators), never approve from here
            return canReopen ? (
              <span onClick={(e) => e.stopPropagation()}>
                <Button variant="ghost" size="sm" disabled={reopenM.isPending} title={t("reopenTitle")}
                  onClick={() => reopenM.mutate(item.id)}>
                  <RotateCcw size={12} /> {t("reopen")}
                </Button>
              </span>
            ) : <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("closedAutoLabel")}</span>;
          }
          if (!canAct) {
            return <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("viewOnly")}</span>;
          }
          return (
            <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, alignItems: "flex-start" }} onClick={(e) => e.stopPropagation()}>
              {/* AA-728 (feedback r1) — two-row Actions cell so it still fits 1440px with the full
                  TEXT Regenerate button restored (#605's icon-only button was too small to read).
                  Row 1: Regenerate, only when the server marked the row retryable. Row 2: the
                  always-present Dismiss · Reject · Approve. */}
              {item.retryable && (
                <Button variant="primary" size="sm" disabled={busy} onClick={() => setRegenItems([item])}
                  title={t("regenerateTitle")}>
                  <RotateCcw size={12} /> {t("regenerate")}
                </Button>
              )}
              <div style={{ display: "flex", gap: SPACE.xs, alignItems: "center", whiteSpace: "nowrap", flexWrap: "nowrap" }}>
                <DismissButton hidden={dismissHidden(item)} disabled={busy} title={t("dismissTitle")}
                  label={t("dismiss")} onClick={() => setReasonAction({ action: "dismiss", item })} />
                <Button variant="danger" size="sm" disabled={busy} onClick={() => setReasonAction({ action: "reject", item })}>
                  {t("reject")}
                </Button>
                <ApproveButton refused={approveRefused} ok={ok} busy={busy} label={t("approve")}
                  onApprove={() => approveM.mutate(item.id)} />
              </div>
              {approveRefused && <ApproverWait a={item.assignment} viewerName={userName} />}
            </div>
          );
        },
      },
    ],
    // bands / canApprove (the pass line): the score colour and the Approve rule follow the thresholds in force
    [approveM, reopenM, canAct, canReopen, t, ta, bands, canApprove, setRegenItems, setReasonAction, approveRefused,
      dismissHidden, userName],
  );

  // ── Non-blocking regenerate: mark rows regenerating, close modal, let the poll refresh ──
  function onEnqueued(_tourIds: string[], reviewIds: string[]) {
    setRegenerating((prev) => {
      const next = new Set(prev);
      reviewIds.forEach((id) => next.add(id));
      return next;
    });
    toast.success(
      reviewIds.length > 1
        ? t("queuedMany", reviewIds.length)
        : t("queuedOne"),
    );
    setRegenItems([]);
  }

  return (
    <PageFrame>
      <style>{`@keyframes spin{to{transform:rotate(360deg)}}.spin{animation:spin .8s linear infinite}`}</style>

      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <div style={{ textAlign: "center" }}>
            <div
              style={{
                fontFamily: sans,
                fontVariantNumeric: "tabular-nums",
                fontSize: TYPE.h2,
                fontWeight: 600,
                color: K.accentDeep,
                letterSpacing: "-0.02em",
              }}
            >
              {total}
            </div>
            <div style={{ fontSize: TYPE.caption, color: K.muted }}>
              {t(STATUS_LABEL[filterStatus] ?? "total")}
            </div>
          </div>
        }
      />

      {/* AA-1409: the "closed automatically" view a Today link opened */}
      <ClosedBanner closed={filterClosed} onClear={() => { setFilterClosed("all"); setPageIndex(0); }} />

      {/* status/country/score filters — rendered as DataTable toolbarExtra */}
      {tourFilter && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: SPACE.sm,
            marginBottom: SPACE.lg,
            padding: `${SPACE.sm} ${SPACE.md}`,
            borderRadius: 8,
            background: K.accentTint,
            border: `1px solid ${K.accent}`,
            fontSize: TYPE.caption,
            color: K.ink,
          }}
        >
          <Filter size={13} style={{ color: K.accentDeep }} />
          <span>
            {t("showingFor")}<strong>{tourFilterName || t("oneSelectedTour")}</strong>{t("only")}
          </span>
          <Button size="sm" variant="ghost" onClick={() => { setTourFilter(null); setPageIndex(0); }}
            style={{ marginLeft: "auto" }}>
            <X size={12} /> {t("clearFilter")}
          </Button>
        </div>
      )}

      {/* Legend */}
      {!isLoading && filtered.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", columnGap: SPACE.lg, rowGap: SPACE.xs, alignItems: "center", marginBottom: SPACE.md, fontSize: TYPE.caption, color: K.muted }}>
          <span style={{ fontWeight: 600 }}>{t("reasonColors")}</span>
          {(["red", "amber", "gray"] as const).map((sev) => (
            <span key={sev} style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
              <span
                style={{
                  width: 10,
                  height: 10,
                  borderRadius: 3,
                  background: SEV_STYLE[sev].bg,
                  border: `1px solid ${SEV_STYLE[sev].border}`,
                  display: "inline-block",
                }}
              />
              {sev === "red" ? t("sevRed") : sev === "amber" ? t("sevAmber") : t("sevGray")}
            </span>
          ))}
        </div>
      )}

      <DataTable<ReviewItem>
        data={filtered}
        columns={columns}
        tableId="review-queue"
        getRowId={(r) => r.id}
        userId={userName || "admin"}
        loading={isLoading}
        error={isError ? (error instanceof Error ? error.message : t("loadFailed")) : null}
        onRetry={() => refetch()}
        searchable
        searchPlaceholder={t("searchTours")}
        enableSelection
        enableSavedViews
        enableCsv
        csvFilename="review-queue"
        pageSize={pageSize}
        pageSizeOptions={[25, 50, 100, 200]}
        serverPagination={{
          pageIndex,
          pageSize,
          total,
          onChange: (pi, ps) => {
            setPageIndex(ps !== pageSize ? 0 : pi);
            setPageSize(ps);
          },
        }}
        // S309 UAT F6: under a reviewer filter the empty state says what that filter found nothing of; AA-1406 F4:
        // then the would-publish filter and any other filter (lib/reviewPolicy queueEmpty)
        emptyTitle={empty.title}
        emptyDescription={empty.body}
        // AA-601 — the Tour column is capped (names ellipsize) so the 4-button Actions cell fits a
        // 1440px screen; narrower screens scroll the table inside its wrapper.
        // S248 AA-760 — the filter group wraps: at 400 px the three selects + Refresh (~480 px) ran past
        // the screen and were cut off by the scrolling <main>. The group may shrink (minWidth 0) so the
        // kit toolbar can put it on its own line, then the selects wrap inside it.
        toolbarExtra={
          <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center", minWidth: 0, maxWidth: "100%" }}>
            <Select value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)} style={selectStyle}
              aria-label={t("filterStatusAria")}>
              <option value="pending">{t("statusPending")}</option>
              <option value="approved">{t("statusApproved")}</option>
              <option value="rejected">{t("statusRejected")}</option>
              <option value="dismissed">{t("statusDismissed")}</option>
              <option value="all">{t("statusAll")}</option>
            </Select>
            <Select value={filterCountry} onChange={(e) => setCountry(e.target.value)} style={selectStyle}
              aria-label={t("filterCountryAria")}>
              <option value="all">{t("allCountries")}</option>
              {countries.map((c) => (
                <option key={c.country} value={c.country}>
                  {c.country} ({c.n})
                </option>
              ))}
            </Select>
            <Select value={filterScore} onChange={(e) => setScore(e.target.value)} style={selectStyle}
              aria-label={t("filterScoreAria")}>
              <option value="all">{t("allScores")}</option>
              <option value="critical">{t("critical", filterNums.low)}</option>
              <option value="low">{t("low", filterNums.low, filterNums.belowPass)}</option>
              <option value="ok">{t("ok", filterNums.pass)}</option>
            </Select>
            <Select value={filterPolicy} onChange={(e) => setPolicy(e.target.value)} style={selectStyle}
              aria-label={t("policyBadge")}>
              <option value="all">{t("allReviews")}</option>
              <option value={POLICY_FILTER}>{t("policyFilter", policyCount)}</option>
              <option value={NO_POLICY_FILTER}>{t("noPolicyFilter")}</option>
            </Select>
            <WouldPublishFilter on={filterWouldPublish} facets={data?.facets} onChange={setWouldPublish}
              selectStyle={selectStyle} />
            <AssignControls status={filterStatus} value={filterAssign} onChange={setAssign} canAct={canAct}
              selectStyle={selectStyle} onAssignUnassigned={() => setAssignTarget({ allUnassigned: true,
                view: { policy: filterPolicy, country: filterCountry, score: filterScore, tourId: tourFilter } })} />
            <Button variant="ghost" size="sm" onClick={() => refetch()}>
              <RotateCcw size={12} style={{ animation: isFetching ? "spin .8s linear infinite" : undefined }} /> {t("refresh")}
            </Button>
          </div>
        }
        onRowClick={(row) => router.push(`/admin/review/${encodeURIComponent(row.id)}`)}
        rowTestId={() => "review-row"}
        bulkActions={!canAct ? undefined : ({ selectedRows, clearSelection }) => {
          // AA-728 — Regenerate only the retryable rows; non-retryable rows (raw too thin, needs a
          // person, or Sonnet already failed) are skipped. If none are retryable the action is
          // disabled with a tooltip.
          const retryable = selectedRows.filter((r) => r.retryable);
          const skipped = selectedRows.length - retryable.length;
          const noneRetryable = retryable.length === 0;
          return (<>
            <ApproveWouldPublish rows={selectedRows} hidden={approveRefused} toast={toast}
              onDone={() => { clearSelection(); invalidate(); }} />
            <Button variant="ghost" size="sm" onClick={() => {
              // the selection stays until the dialog assigns (Cancel keeps it)
              setAssignTarget({ ids: selectedRows.map((r) => r.id) });
              setClearOnAssign(() => clearSelection);
            }}>
              <UserCheck size={12} /> {ta("assignSelected", selectedRows.length)}
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={noneRetryable}
              title={
                noneRetryable
                  ? t("noneRetryable")
                  : skipped > 0
                    ? t("regenSkip", retryable.length, skipped)
                    : t("regenSelectedTitle")
              }
              onClick={() => {
                setRegenItems(retryable);
                if (skipped > 0) {
                  toast.info(t("regenSkipped", retryable.length, skipped));
                }
                clearSelection();
              }}
            >
              <RotateCcw size={12} /> {t("regenSelected")}
              {skipped > 0 ? ` (${retryable.length})` : ""}
            </Button>
          </>);
        }}
      />

      {reasonAction && (
        <ReasonActionModal
          key={`${reasonAction.action}-${reasonAction.item.id}`}
          action={reasonAction.action}
          item={reasonAction.item}
          busy={rejectM.isPending || dismissM.isPending}
          onClose={() => setReasonAction(null)}
          onConfirm={(reason, note) => (reasonAction.action === "reject" ? rejectM : dismissM).mutate({ id: reasonAction.item.id, reason, note })}
        />
      )}

      {assignTarget && (
        <AssignModal target={assignTarget} onClose={() => setAssignTarget(null)} onDone={(r) => {
          toastAssigned(toast, ta, r);
          clearOnAssign?.();
          setClearOnAssign(null);
          setAssignTarget(null);
          invalidate();
        }} />
      )}

      {regenItems.length > 0 && (
        <RegenerateModal items={regenItems} onClose={() => setRegenItems([])} onEnqueued={onEnqueued} />
      )}

      {!isLoading && filtered.length === 0 && !isError && (
        <div style={{ textAlign: "center", padding: `${space(5)} 0` }}>
          <CheckCircle size={32} style={{ margin: `0 auto ${SPACE.sm}`, color: K.success, display: "block" }} />
        </div>
      )}
    </PageFrame>
  );
}

/** The queue as the URL asks for it. AA-1190 (S296 live check): the link is read with useSearchParams, never
 *  window.location: on a client-side <Link> click (the My work tiles) the page renders before the browser URL changes,
 *  so a window.location read saw the previous page's query and the queue opened unfiltered. A new link (Back /
 *  Forward, the menu link without a filter, another tile) remounts the queue on what it asks for (the page never
 *  writes the URL itself, so only a navigation changes it); the person's own filter picks hold until then. */
function ReviewQueueFromUrl() {
  const search = useSearchParams().toString();
  const link = { ...reviewLinkFromSearch(search), status: statusFromSearch(search), closed: closedFromSearch(search),
    wouldPublish: wouldPublishFromSearch(search) };
  return <ReviewQueueInner key={`${link.policy}|${link.tourId ?? ""}|${link.assign}|${link.status}|${link.closed}|${
    link.wouldPublish}`} link={link} />;
}

export default function AdminReviewPage() {
  return (
    <ToastProvider>
      {/* useSearchParams: a Suspense boundary for `next build`. */}
      <Suspense>
        <ReviewQueueFromUrl />
      </Suspense>
    </ToastProvider>
  );
}
