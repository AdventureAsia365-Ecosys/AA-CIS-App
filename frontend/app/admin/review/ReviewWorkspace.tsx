"use client";
// app/admin/review/ReviewWorkspace.tsx
// AA-1376 (S305 UX rework) — one review of the Review Queue as a full-width page (/admin/review/[id]), replacing the
// 760 px drawer the tech lead found hard to read and use (S305): a sticky header (tour, progress, finding navigation,
// tabs), the days first (each day: source on the left, ONE highlighted editor on the right, its findings under it;
// DaysTab.tsx), the other fields and the source check behind their own tabs, and a sticky bottom bar that follows the
// steps fix -> save draft -> confirm -> publish (ActionBar.tsx). The confirm step (PublishDialog.tsx) shows the
// before / after of every changed day and field. The API is the drawer's: GET findings, PUT draft (saveReviewDraft),
// POST publish; the queue row (GET review-queue?tour_id=) gives the name, the country and the AI text the diff starts
// from. State: useWorkspaceEdits.ts (edits), useFindingNav.ts (findings, J / K).

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ArrowLeft, CheckCircle2 } from "lucide-react";
import {
  Button, Callout, EmptyState, K, PageFrame, PageFrameBody, RADIUS, SPACE, Spinner, TYPE, useCanWrite, useConfirm, useLang,
  useT,
} from "../../_kit";
import { StaffNote, noteDirty } from "../_components/StaffNote";
import { ActionBar } from "./ActionBar";
import { ClaimChecks } from "./ClaimChecks";
import { DaysTab } from "./DaysTab";
import type { EditorLinks } from "./DayEditor";
import { D } from "./days.messages";
import { M } from "./messages";
import { PlainFields } from "./PlainFields";
import { PublishDialog } from "./PublishDialog";
import { changesOf, stepInputOf, toggled } from "./publishStep";
import { fetchReviewFindings, fetchReviewQueue, saveReviewNote } from "./reviewApi";
import { mapRow, type ReviewItem } from "./reviewModel";
import { useFindingNav } from "./useFindingNav";
import { SourcePanel } from "./SourcePanel";
import { S } from "./sourceCheck.messages";
import { useReviewActions } from "./useReviewActions";
import { CutBanner, SentenceCutDialog } from "./SentenceCutDialog";
import { StaleDialog, useDraftSave } from "./useDraftSave";
import { useSentenceCut } from "./useSentenceCut";
import { useSourceAnswers } from "./useSourceAnswers";
import { useWorkspaceEdits, type WorkspaceEdits } from "./useWorkspaceEdits";
import { W } from "./workspace.messages";
import { WorkspaceHeader, type WorkspaceTab } from "./WorkspaceHeader";
import { confirmCodes, type ReviewWorkspace } from "@/lib/reviewDays";
import { publishBlock, stepStates, workspaceAccess, type AccessInput } from "@/lib/reviewWorkspace";
import { allAnswered } from "@/lib/sourceCheck";

/** The queue row of a review (name, country and the AI text of its version), looked up by its tour. */
async function fetchRow(reviewId: string, tourId: string, lang: "en" | "vi"): Promise<ReviewItem | null> {
  const res = await fetchReviewQueue({ status: "all", page: 1, pageSize: 50, tourId });
  const raw = (res.data ?? []).find((r) => String(r.id) === reviewId);
  return raw ? mapRow(raw, { untitledTour: "", unknownCountry: "", lang }) : null;
}

/** What the signed-in session (`may`: its role, and not read-only) may do on this review (the BFF and the API check every call again); a review that is no
 * longer pending (published, superseded, approved, rejected) opens read only, without the action bar. */
function accessOf(may: Pick<AccessInput, "canWrite" | "canAct" | "canPublish">, ws: ReviewWorkspace) {
  const access = workspaceAccess({
    ...may,
    draftConflict: !!ws.draft_conflict, reviewStatus: ws.review_status, publishRefusal: ws.publish_refusal,
  });
  // AA-1428: an answer about a doubtful sentence belongs to an open review
  return { ...access, canAnswer: access.canLabel && !access.closed };
}

/** What the page shows after a Publish to Master from it. */
type Published = { name: string; draftVersion: number | null };

/** After a publish the review is closed (superseded by the approved row): the page never reloads it into the form,
 * which would show the closed version's AI text again. It says what went live and leads back to the queue. */
function PublishedState({ done }: { done: Published }) {
  const t = useT(W);
  const router = useRouter();
  return (
    <PageFrame>
      <div role="status" data-testid="review-published">
        <EmptyState icon={<CheckCircle2 size={28} color={K.success} />} title={t("publishedTitle")}
          description={t("publishedBody", done.name, done.draftVersion)}
          action={<Button variant="primary" onClick={() => router.push("/admin/review")}>
            <ArrowLeft size={13} /> {t("backToQueue")}</Button>} />
      </div>
    </PageFrame>
  );
}

/** The line above a closed review: it is read only and why. */
function ClosedNotice() {
  const t = useT(W);
  return (
    <div role="note" data-testid="review-closed"
      style={{ border: `1px solid ${K.line}`, background: K.neutralBg, borderRadius: RADIUS.md, padding: SPACE.md,
        fontSize: TYPE.small, color: K.ink, display: "grid", gap: SPACE["2xs"] }}>
      <strong>{t("closedTitle")}</strong>
      <span style={{ color: K.muted }}>{t("closedBody")}</span>
    </div>
  );
}

function LoadState({ failed, onRetry }: { failed: boolean; onRetry: () => void }) {
  const t = useT(W);
  return (
    <PageFrame>
      {failed ? (
        <div role="alert" style={{ fontSize: TYPE.small, color: K.danger, display: "flex", gap: SPACE.sm, alignItems: "center" }}>
          {t("loadFailed")} <Button variant="ghost" size="sm" onClick={onRetry}>{t("retry")}</Button>
        </div>
      ) : (
        <div role="status" style={{ display: "flex", gap: SPACE.sm, alignItems: "center", color: K.muted, fontSize: TYPE.small }}>
          <Spinner size={14} /> {t("loading")}
        </div>
      )}
    </PageFrame>
  );
}

export function ReviewWorkspace({ reviewId }: { reviewId: string }) {
  const lang = useLang();
  const qc = useQueryClient();
  const may = { canWrite: useCanWrite("content.write"), canAct: useCanWrite("review.act"),
    canPublish: useCanWrite("content.publish") };
  const [done, setDone] = useState<Published | null>(null);
  const [note, setNote] = useState<string | null>(null);   // the note being typed: above the form, which a new text remounts
  const key = useMemo(() => ["review-findings", reviewId], [reviewId]);
  // Once published the page shows its published state and does not fetch the closed review again. A new text remounts
  // the form (below), so it is read again only when the page asks: never because the connection came back (AA-1428).
  const { data: ws, isError, refetch } = useQuery({
    queryKey: key, queryFn: () => fetchReviewFindings(reviewId), enabled: done === null, refetchOnReconnect: false,
  });
  const tourId = ws?.tour_id ?? null;
  const { data: row, refetch: refetchRow } = useQuery({
    queryKey: ["review-row", reviewId, tourId, lang],
    queryFn: () => fetchRow(reviewId, tourId as string, lang),
    enabled: !!tourId,
  });
  if (done) return <PublishedState done={done} />;
  if (!ws) return <LoadState failed={isError} onRetry={() => refetch()} />;
  // A new text (saved draft) remounts the form with fresh state; no reset-in-effect (React Compiler rule).
  return (
    <WorkspaceForm key={`${ws.text_from}:${ws.text_sha}`} ws={ws} row={row ?? null} {...accessOf(may, ws)} queryKey={key}
      noteUnsaved={noteDirty(row?.note, note)}
      noteSlot={row && ws.review_status === "pending" && (
        <StaffNote note={row.note} canEdit={may.canAct} draft={note} onDraft={setNote} onSave={async (text) => {
          await saveReviewNote(reviewId, text);
          await Promise.all([refetchRow(), qc.invalidateQueries({ queryKey: ["review-queue"] })]);
        }} />
      )}
      onChanged={async () => {
        await qc.invalidateQueries({ queryKey: ["review-queue"] });
        await refetch();
      }}
      onPublished={async (p) => {
        setDone(p);
        await qc.invalidateQueries({ queryKey: ["review-queue"] });
      }} />
  );
}

/** The browser asks before a reload or a tab close while edits are unsaved. */
function useUnloadGuard(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return;
    const onUnload = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", onUnload);
    return () => window.removeEventListener("beforeunload", onUnload);
  }, [dirty]);
}

/** Something typed on the page is not saved: the tour text or the note (AA-1488). */
function useUnsaved(...dirty: boolean[]): boolean {
  const any = dirty.some(Boolean);
  useUnloadGuard(any);
  return any;
}

/** The header's tour name: the queue row's, else the version's own name, else "Untitled tour". */
function tourName(row: ReviewItem | null, ws: ReviewWorkspace, untitled: string): string {
  return row?.name || String(ws.fields.aa_name || "") || untitled;
}

const TAB_LABEL = { days: "tabDays", fields: "tabFields", source: "tabSource" } as const;

function TabBody({ tab, ws, ed, readOnly, canLabel, links, showAll, onToggleAll }: {
  tab: WorkspaceTab; ws: ReviewWorkspace; ed: WorkspaceEdits; readOnly: boolean; canLabel: boolean; links: EditorLinks;
  showAll: boolean; onToggleAll: () => void;
}) {
  const t = useT(W);
  return (
    <div role="tabpanel" aria-label={t(TAB_LABEL[tab])}
      style={{ display: "grid", gap: SPACE.lg, gridTemplateColumns: "minmax(0, 1fr)", maxWidth: 1600 }}>
      {tab === "days" && <DaysTab ws={ws} ed={ed} readOnly={readOnly} links={links} showAll={showAll} onToggleAll={onToggleAll} />}
      {tab === "fields" && (
        <>
          <p style={{ margin: 0, fontSize: TYPE.caption, color: K.muted }}>{t("otherFieldsHelp")}</p>
          <PlainFields ws={ws} plain={ed.plain} readOnly={readOnly} links={links} onChange={ed.setPlainField} />
        </>
      )}
      {tab === "source" && <ClaimChecks reviewId={ws.review_id} canLabel={canLabel} onAnswer={links.source.answer} />}
    </div>
  );
}

/** AA-1428: every doubtful sentence is kept and nothing was edited: what happens next. */
function AnsweredNotice({ show }: { show: boolean }) {
  const t = useT(S);
  if (!show) return null;
  return <Callout tone="success" role="status" testId="review-all-answered">{t("allAnswered")}</Callout>;
}

function WorkspaceForm({ ws, row, noteSlot, noteUnsaved, readOnly, closed, canLabel, canAnswer, mayPublish, refusal, onChanged, onPublished, queryKey }: {
  ws: ReviewWorkspace; row: ReviewItem | null; readOnly: boolean; closed: boolean; canLabel: boolean; canAnswer: boolean;
  mayPublish: boolean; refusal: string | null; onChanged: () => Promise<void>; onPublished: (p: Published) => Promise<void>;
  queryKey: readonly unknown[]; noteSlot: ReactNode; noteUnsaved: boolean;
}) {
  const t = useT(W);
  const td = useT(D);
  const tm = useT(M);
  const router = useRouter();
  const { confirm, confirmDialog } = useConfirm();
  const ed = useWorkspaceEdits(ws, td("reasonDefault"));
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [tab, setTab] = useState<WorkspaceTab>("days");
  const [showAll, setShowAll] = useState(false);
  const [dialog, setDialog] = useState(false);
  const name = tourName(row, ws, tm("untitledTour"));
  const act = useReviewActions(ws, onChanged, queryKey,
    () => onPublished({ name, draftVersion: ws.draft?.version_num ?? null }));
  const fnav = useFindingNav(ws, ed, showAll, setTab, setShowAll);
  const unsaved = useUnsaved(ed.dirty, noteUnsaved);

  const mustFix = ws.findings.filter((f) => f.severity === "block").length;
  const codes = confirmCodes(ws.findings);
  const stepIn = stepInputOf(ws, ed.dirty, mustFix, codes, ticked, act.checks);
  const block = publishBlock(stepIn);
  const itinFindings = ws.findings.filter((f) => f.field === "aa_itineraries").length;
  const cut = useSentenceCut(ws, ed, fnav.goTo);
  const { source, panel, closePanel } = useSourceAnswers({ ws, queryKey, dirty: ed.dirty, confirm,
    canAnswer, nav: fnav, canRemove: !readOnly, onRemove: cut.open });
  const draft = useDraftSave(ws, ed, act, cut);
  const answered = allAnswered(ws, ed.dirty);
  const links: EditorLinks = {
    keyOf: fnav.keyOf, activeKey: fnav.activeKey, onSelect: (k) => fnav.select(k, true), register: fnav.register,
    source,
  };

  async function back() {
    const leave = !unsaved || await confirm({ title: t("leaveTitle"), body: t("leaveBody"), confirmLabel: t("leaveConfirm"),
      cancelLabel: t("cancel"), destructive: true });
    if (leave) router.push("/admin/review");
  }

  async function publish() {
    if (await act.publish(ticked)) setDialog(false);
  }

  const diff = changesOf(row, ws);
  return (
    <PageFrame variant="split">
      {confirmDialog}
      <WorkspaceHeader ws={ws} name={name}
        country={row?.country || null} readOnly={readOnly} navCount={fnav.nav.length} activeIndex={fnav.activeIndex}
        onPrev={() => fnav.step(-1)} onNext={() => fnav.step(1)} onBack={back} tab={tab} onTab={setTab}
        dayFindings={itinFindings} fieldFindings={ws.findings.length - itinFindings} />
      <PageFrameBody style={{ flex: 1 }}>
        {closed && <ClosedNotice />}
        {noteSlot}
        <AnsweredNotice show={answered} />
        <CutBanner cut={cut} />
        <TabBody tab={tab} ws={ws} ed={ed} readOnly={readOnly} canLabel={canLabel} links={links} showAll={showAll}
          onToggleAll={() => setShowAll((v) => !v)} />
      </PageFrameBody>
      {!readOnly && (
        <ActionBar steps={stepStates(stepIn)} attest={ws.human_attest_publish} reason={ed.reason} reasonOk={ed.reasonOk}
          onReason={ed.setReason} dirtyCount={ed.dirtyCount} draftVersion={ws.draft?.version_num ?? null} busy={act.busy}
          canSave={act.busy === null && ed.dirty && ed.reasonOk} onSave={draft.save} mayPublish={mayPublish} block={block}
          mustFix={mustFix} onReview={() => setDialog(true)} refusal={refusal}
          refusalMessage={ws.publish_refusal_message} answered={answered} />
      )}
      <SentenceCutDialog cut={cut} />
      <StaleDialog draft={draft} busy={act.busy !== null} />
      <SourcePanel panel={panel} onClose={closePanel} rows={ws.source_fields} />
      {dialog && (
        <PublishDialog open onClose={() => setDialog(false)} ws={ws} days={diff.days} fields={diff.fields} codes={codes}
          ticked={ticked} block={block} busy={act.busy} onPublish={publish} onChecks={(id) => act.runChecks(id)}
          onTick={(c, on) => setTicked((s) => toggled(s, c, on))} />
      )}
    </PageFrame>
  );
}

