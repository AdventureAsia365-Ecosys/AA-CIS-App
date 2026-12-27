"use client";
// app/admin/tours/[key]/HeldReview.tsx — AA-1304 (slice 5 of the tour workspace): the version of this tour that waits for
// review, on top of History & approvals: why it is held (the Review Queue row's own words), who sent it and when, what
// is still open, and the decision. Every rule, dialog and call is the Review Queue's: canApproveRow and Approve / Reject
// (useRowDecisions, ReasonActionModal), the publish steps and dialog of an edited draft (publishBlock, PublishDialog,
// useReviewActions) and the API's publish refusal (ApprovalNote). lib/tourReview.ts only narrows them: a version with a
// "Must fix" finding or an unanswered doubt is decided on its review page, which has the source and the editor.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle, Send, X } from "lucide-react";
import { useCallback, useRef, useState, type ReactNode } from "react";
import {
  Button, Callout, DateText, K, KitLink, SPACE, Spinner, TYPE, useAdminIdentity, useCanWrite, useConfirm, useLang, useT,
} from "../../../_kit";
import { useContentPublishMode } from "../../../_kit/useSessionAccess";
import { can } from "@/lib/rbac";
import { modeRefusal } from "@/lib/publishRefusal";
import { confirmCodes, type ReviewWorkspace } from "@/lib/reviewDays";
import { publishBlock, workspaceAccess } from "@/lib/reviewWorkspace";
import { decider, decisionNote, heldAction, openChecks, sentApart, type OpenChecks } from "@/lib/tourReview";
import type { Workspace } from "@/lib/tourWorkspace";
import { ApprovalNote } from "../../_components/ApprovalNote";
import { usePassLine } from "../../_components/useQualityThresholds";
import { ApproverWait } from "../../review/AssignModal";
import { D } from "../../review/days.messages";
import { M } from "../../review/messages";
import { PolicyCell, RewordedCopyNote } from "../../review/PolicyPassages";
import { PublishDialog } from "../../review/PublishDialog";
import { ReasonActionModal } from "../../review/ReasonActionModal";
import { changesOf, stepInputOf, toggled } from "../../review/publishStep";
import { fetchReviewFindings, fetchReviewQueue } from "../../review/reviewApi";
import { mapRow, type ReviewItem } from "../../review/reviewModel";
import { canApproveRow } from "../../review/RowActions";
import { RowReason } from "../../review/RowReason";
import { useReviewActions } from "../../review/useReviewActions";
import { useRowDecisions } from "../../review/useRowDecisions";
import { W } from "../../review/workspace.messages";
import { WouldPublishBadge } from "../../review/WouldPublish";
import { HR } from "./heldReview.messages";

type Waiting = NonNullable<Workspace["history"]["waiting"]>;
/** What the last decision did: said in the section, not only in a toast, and focused. */
type Outcome = { tone: "success" | "warning" | "danger"; title: string; text: string };

const PENDING_ROWS = 20;   // technical-constant: response bound (a tour has one or two waiting versions)
const ROW = { display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center" } as const;
const NOTE = { margin: 0, fontSize: TYPE.small, color: K.ink, overflowWrap: "anywhere" } as const;

const findingsKey = (id: string) => ["review-findings", id] as const;   // the review page's own cache key

function When({ at }: { at: string | null | undefined }) {
  return <>{" · "}{at ? <DateText value={at} /> : "—"}</>;
}

type SentMark = NonNullable<Waiting["draft"]>;

/** "Edited by a person as draft v5 · sent for approval by … · date" (the send part only for a mark that covers it). */
function DraftLine({ version, mark }: { version: number; mark: SentMark | null }) {
  const t = useT(HR);
  return (
    <>
      {t("editedAs", version)}
      {mark && <>{" · "}{mark.sent_by ? t("draftSentBy", mark.sent_by) : t("draftSent")}<When at={mark.sent_at} /></>}
    </>
  );
}

/** The send mark of the draft `version`, or null when it was never sent or changed since. */
function markOf(waiting: Waiting | undefined, version: number): SentMark | null {
  const mark = waiting?.draft;
  return mark?.current && mark.version_num === version ? mark : null;
}

function SentLine({ item, draft, waiting }: { item: ReviewItem; draft: ReviewWorkspace["draft"]; waiting: Waiting | undefined }) {
  const t = useT(HR);
  const sent = waiting?.reviews?.find((r) => r.id === item.id);
  return (
    <>
      <p style={NOTE} data-testid="tw-held-sent">
        {sent?.sent_by ? t("sentBy", sent.sent_by) : t("sentByNobody")}<When at={sent?.sent_at ?? item.raw.created_at} />
      </p>
      {draft && (
        <p style={NOTE} data-testid="tw-held-draft">
          <DraftLine version={draft.version_num} mark={markOf(waiting, draft.version_num)} />
        </p>
      )}
    </>
  );
}

/** Why it is held: the cells of the queue's Reasons column. */
function Why({ item }: { item: ReviewItem }) {
  const t = useT(HR);
  return (
    <div style={{ display: "grid", gap: SPACE.xs, justifyItems: "start" }} data-testid="tw-held-why">
      <WouldPublishBadge on={item.wouldPublish} />
      {item.policyReview && <PolicyCell pr={item.policyReview} pending />}
      <RewordedCopyNote rc={item.rewordedCopy} />
      {item.heldForApproval ? <p style={NOTE}>{t("heldForApproval")}</p> : <RowReason item={item} />}
    </div>
  );
}

/** What is still open, in words; nothing when nothing is. */
function OpenList({ open }: { open: OpenChecks }) {
  const t = useT(HR);
  const lines = [open.mustFix > 0 && t("openMustFix", open.mustFix), open.source > 0 && t("openSource", open.source),
    open.confirm > 0 && t("openConfirm", open.confirm)].filter((x): x is string => !!x);
  if (lines.length === 0) return null;
  return (
    <div data-testid="tw-held-open">
      <p style={{ ...NOTE, fontWeight: 600 }}>{t("openTitle")}</p>
      <ul style={{ margin: 0, paddingLeft: SPACE.lg, fontSize: TYPE.small, color: K.ink }}>
        {lines.map((l) => <li key={l}>{l}</li>)}
      </ul>
    </div>
  );
}

function ReviewLink({ item }: { item: ReviewItem }) {
  const t = useT(HR);
  return (
    <KitLink href={`/admin/review/${encodeURIComponent(item.id)}`}
      style={{ fontSize: TYPE.small, fontWeight: 600, color: K.accentDeep }}>{t("openReview")}</KitLink>
  );
}

type Report = (o: Outcome) => Promise<void>;

/** Publish the edited draft: the review page's confirm step (the changes, the confirmations, the checks). */
function PublishDraft({ item, ws, report }: { item: ReviewItem; ws: ReviewWorkspace; report: Report }) {
  const t = useT(HR);
  const tw = useT(W);
  const [open, setOpen] = useState(false);
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const refusedWith = useRef("");
  const version = ws.draft?.version_num ?? null;
  const act = useReviewActions(ws,
    () => report({ tone: "danger", title: t("notDone"), text: refusedWith.current }), findingsKey(ws.review_id),
    () => {
      setOpen(false);   // before the reads: the section says what went live and takes the focus
      return report({ tone: "success", title: tw("publishedTitle"), text: tw("publishedBody", item.name, version) });
    },
    (message) => { refusedWith.current = message; });
  const codes = confirmCodes(ws.findings);
  const block = publishBlock(stepInputOf(ws, false, openChecks(ws.findings).mustFix, codes, ticked, act.checks));
  const diff = changesOf(item, ws);
  return (
    <>
      <Button variant="primary" onClick={() => setOpen(true)} testId="tw-held-publish">
        <Send size={13} /> {tw("reviewPublish")}
      </Button>
      {open && (
        <PublishDialog open onClose={() => setOpen(false)} ws={ws} days={diff.days} fields={diff.fields} codes={codes}
          ticked={ticked} block={block} busy={act.busy} onChecks={(id) => act.runChecks(id)}
          onPublish={() => void act.publish(ticked)}
          onTick={(c, on) => setTicked((s) => toggled(s, c, on))} />
      )}
    </>
  );
}

/** Approve the version as it is, and Reject with a reason: the queue's own calls (useRowDecisions). */
function RowDecision({ item, approve, reject, report }: { item: ReviewItem; approve: boolean; reject: boolean; report: Report }) {
  const t = useT(HR);
  const tm = useT(M);
  const { confirm, confirmDialog } = useConfirm();
  const [asking, setAsking] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const tell = (message: string) => report({ tone: "danger", title: t("notDone"), text: message });
  const { approveM, rejectM } = useRowDecisions({
    // Live only when the API says so: the approval is saved even when the publish after it failed.
    onApproved: ({ exported }) => void report(exported === true
      ? { tone: "success", title: tm("approved"), text: t("approvedBody", item.name, item.version_num) }
      : { tone: "warning", title: t("notLiveTitle"), text: t("notLiveBody", item.name, item.version_num) }),
    onRejected: () => {
      setAsking(false);
      void report({ tone: "success", title: tm("rejected"), text: t("rejectedBody", item.name, item.version_num) });
    },
    // A refused Reject keeps its dialog and the note typed in it: the page is read again once the dialog closes.
    onRefused: (message) => { if (asking) setRefused(message); else void tell(message); },
  });
  const busy = approveM.isPending || rejectM.isPending;
  async function onApprove() {
    if (await confirm({ title: t("approveTitle", item.version_num), body: t("approveBody", item.name), confirmLabel: tm("approve"),
      cancelLabel: tm("cancel") })) approveM.mutate(item.id);
  }
  function onClose() {
    setAsking(false);
    if (refused !== null) void tell(refused);
    setRefused(null);
  }
  return (
    <>
      {confirmDialog}
      {approve && (
        <Button variant="primary" disabled={busy} onClick={() => void onApprove()} testId="tw-held-approve">
          {approveM.isPending ? <Spinner size={12} color="currentColor" /> : <CheckCircle size={13} />} {tm("approve")}
        </Button>
      )}
      {reject && (
        <Button variant="secondary" disabled={busy} onClick={() => setAsking(true)} testId="tw-held-reject">
          <X size={13} /> {tm("reject")}
        </Button>
      )}
      {asking && (
        <ReasonActionModal action="reject" item={item} busy={rejectM.isPending} onClose={onClose}
          onConfirm={(reason, note) => { setRefused(null); rejectM.mutate({ id: item.id, reason, note }); }} />
      )}
    </>
  );
}

/** Who decides, as the queue and the review page answer it for this caller. */
function useDecider(ws: ReviewWorkspace) {
  const { role } = useAdminIdentity();
  const canWrite = useCanWrite();
  const mode = modeRefusal(useContentPublishMode());
  const canAct = can(role, "review.act");
  const access = workspaceAccess({ canWrite: can(role, "content.write"), canAct, canPublish: can(role, "content.publish"),
    draftConflict: !!ws.draft_conflict, reviewStatus: ws.review_status, publishRefusal: ws.publish_refusal });
  return decider({ canWrite, canAct, mayPublish: access.mayPublish, refusal: access.refusal, mode });
}

/** The tour's open edit is based on another version: the review page's own words. */
function ConflictNote({ conflict }: { conflict: ReviewWorkspace["draft_conflict"] }) {
  const td = useT(D);
  if (!conflict) return null;
  return (
    <Callout tone="warning" testId="tw-held-conflict">
      {td("draftConflict", conflict.version_num, conflict.base_version_num)}</Callout>
  );
}

function Decision({ item, ws, report }: { item: ReviewItem; ws: ReviewWorkspace; report: Report }) {
  const t = useT(HR);
  const { userName } = useAdminIdentity();
  const who = useDecider(ws);
  const passLine = usePassLine();
  const open = openChecks(ws.findings);
  const action = heldAction({ open, hasDraft: !!ws.draft, hasConflict: !!ws.draft_conflict,
    canApprove: canApproveRow(item, passLine) });
  const note = decisionNote(who, action);
  const release = who.release ? action : "queue";
  return (
    <div style={{ display: "grid", gap: SPACE.sm }}>
      <ConflictNote conflict={ws.draft_conflict} />
      <OpenList open={open} />
      {who.release && action === "queue" && <p style={NOTE} data-testid="tw-held-in-queue">{t("decideThere")}</p>}
      {note && (
        <div>
          <ApprovalNote code={note} serverMessage={ws.publish_refusal_message} testId="tw-held-note" />
          {item.assignment && <ApproverWait a={item.assignment} viewerName={userName} />}
        </div>
      )}
      <div style={ROW}>
        {release === "publish" && <PublishDraft item={item} ws={ws} report={report} />}
        <RowDecision item={item} approve={release === "approve" && who.approve} reject={who.reject} report={report} />
        <ReviewLink item={item} />
      </div>
    </div>
  );
}

/** One waiting version. Its text is the review page's read, so a saved draft or an answer given there shows here. */
function HeldVersion({ item, waiting, report }: { item: ReviewItem; waiting: Waiting | undefined; report: Report }) {
  const t = useT(HR);
  const { data: ws, isError, refetch } = useQuery({ queryKey: findingsKey(item.id), queryFn: () => fetchReviewFindings(item.id),
    refetchOnMount: "always" });
  let body: ReactNode;
  // A changed text starts the decision again: a confirmation ticked for the old words never publishes the new ones.
  if (ws) body = <Decision key={`${ws.text_from}:${ws.text_sha}`} item={item} ws={ws} report={report} />;
  else if (isError) body = <Failed onRetry={() => void refetch()}><ReviewLink item={item} /></Failed>;
  else body = <div role="status" style={{ ...ROW, color: K.muted, fontSize: TYPE.small }}><Spinner size={14} /> {t("loading")}</div>;
  return (
    <div data-testid="tw-held-version" style={{ display: "grid", gap: SPACE.sm }}>
      <h3 style={{ margin: 0, fontSize: TYPE.h3, color: K.ink }}>{t("title", item.version_num)}</h3>
      <SentLine item={item} draft={ws?.draft ?? null} waiting={waiting} />
      <Why item={item} />
      {body}
    </div>
  );
}

function Failed({ onRetry, children }: { onRetry: () => void; children?: ReactNode }) {
  const t = useT(HR);
  return (
    <Callout tone="danger" role="alert"
      actions={<><Button variant="ghost" size="sm" onClick={onRetry}>{t("retry")}</Button>{children}</>}>{t("loadFailed")}</Callout>
  );
}

/** A draft a writer sent for approval that belongs to no waiting version: it is published where it was written. */
function SentDraft({ mark, tourId }: { mark: SentMark; tourId: string }) {
  const t = useT(HR);
  return (
    <p style={NOTE} data-testid="tw-sent-draft">
      <DraftLine version={mark.version_num} mark={mark} />{" "}
      <KitLink href={`/admin/master-content?tour=${encodeURIComponent(tourId)}`}
        style={{ fontWeight: 600, color: K.accentDeep }}>{t("openDraft")}</KitLink>
    </p>
  );
}

/** What the last decision did, and `report`: say it, read the tour and its reviews again, then put the focus on what was
 *  said (the button that had it may be gone). */
function useOutcome(tourKey: string) {
  const qc = useQueryClient();
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const said = useRef<HTMLDivElement>(null);
  const report = useCallback<Report>(async (o) => {
    setOutcome(o);
    await Promise.all([["review-queue"], ["review-queue-sync"], ["review-findings"], ["tour-workspace", tourKey]]
      .map((queryKey) => qc.invalidateQueries({ queryKey })));
    // after React has shown the new answers: a refusal keeps its dialog, and the focus in it
    setTimeout(() => { if (!document.querySelector('[role="dialog"]')) said.current?.focus(); }, 0);
  }, [qc, tourKey]);
  return { outcome, said, report };
}

/** The waiting reviews of the tour, under the queue's own key, so a decision on either page reads both again. */
function useWaitingRows(tourId: string) {
  const tm = useT(M);
  const lang = useLang();
  const q = useQuery({
    queryKey: ["review-queue", "tour", tourId],
    queryFn: () => fetchReviewQueue({ status: "pending", page: 1, pageSize: PENDING_ROWS, tourId }),
    refetchOnMount: "always",
  });
  const items = q.data?.data.map((r) =>
    mapRow(r, { untitledTour: tm("untitledTour"), unknownCountry: tm("unknownCountry"), lang }));
  return { items, failed: q.isError && !q.data, retry: () => void q.refetch() };
}

function OutcomeNote({ outcome }: { outcome: Outcome | null }) {
  if (!outcome) return null;
  return (
    <Callout tone={outcome.tone} role={outcome.tone === "success" ? "status" : "alert"} title={outcome.title}
      testId="tw-held-outcome">{outcome.text}</Callout>
  );
}

export function HeldReview({ w, tourKey }: { w: Workspace; tourKey: string }) {
  const tourId = w.summary.tour_id;
  const waiting = w.history.waiting;
  const { outcome, said, report } = useOutcome(tourKey);
  const { items, failed, retry } = useWaitingRows(tourId);
  const sent = sentApart(waiting?.draft, items?.map((item) => item.version_num));
  const shown = [outcome, failed, sent, items?.length].some(Boolean);
  return (
    <div style={shown ? { display: "grid", gap: SPACE.md, marginBottom: SPACE.lg } : undefined} data-testid="tw-held">
      <div ref={said} tabIndex={-1} style={{ outlineOffset: 2 }}><OutcomeNote outcome={outcome} /></div>
      {failed && <Failed onRetry={retry} />}
      {items?.map((item) => <HeldVersion key={item.id} item={item} waiting={waiting} report={report} />)}
      {sent && <SentDraft mark={sent} tourId={tourId} />}
    </div>
  );
}
