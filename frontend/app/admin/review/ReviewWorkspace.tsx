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
import { useEffect, useMemo, useState } from "react";
import {
  Button, K, PageFrame, PageFrameBody, SPACE, Spinner, TYPE, useAdminIdentity, useConfirm, useLang, useT, useToast,
} from "../../_kit";
import { can } from "@/lib/rbac";
import { ActionBar } from "./ActionBar";
import { ClaimChecks } from "./ClaimChecks";
import { DaysTab } from "./DaysTab";
import type { EditorLinks } from "./DayEditor";
import { D } from "./days.messages";
import { M } from "./messages";
import { PlainFields } from "./PlainFields";
import { PublishDialog } from "./PublishDialog";
import { fetchReviewFindings, fetchReviewQueue } from "./reviewApi";
import { draftToPatchValue, mapRow, type ReviewItem } from "./reviewModel";
import { useFindingNav } from "./useFindingNav";
import { useReviewActions } from "./useReviewActions";
import { useWorkspaceEdits, type WorkspaceEdits } from "./useWorkspaceEdits";
import { W } from "./workspace.messages";
import { WorkspaceHeader, type WorkspaceTab } from "./WorkspaceHeader";
import { confirmCodes, draftFields, type ReviewWorkspace } from "@/lib/reviewDays";
import { dayChanges, fieldChanges, fieldText, publishBlock, stepStates } from "@/lib/reviewWorkspace";

/** The queue row of a review (name, country and the AI text of its version), looked up by its tour. */
async function fetchRow(reviewId: string, tourId: string, lang: "en" | "vi"): Promise<ReviewItem | null> {
  const res = await fetchReviewQueue({ status: "all", page: 1, pageSize: 50, tourId });
  const raw = (res.data ?? []).find((r) => String(r.id) === reviewId);
  return raw ? mapRow(raw, { untitledTour: "", unknownCountry: "", lang }) : null;
}

/** What the signed-in role may do on this review (the BFF and the API check every call again). */
function accessOf(role: string, ws: ReviewWorkspace) {
  const canAct = can(role, "review.act");
  return {
    readOnly: !can(role, "content.write") || !!ws.draft_conflict,
    canLabel: canAct,
    mayPublish: canAct || can(role, "content.publish"),
  };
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
  const { role } = useAdminIdentity();
  const key = useMemo(() => ["review-findings", reviewId], [reviewId]);
  const { data: ws, isError, refetch } = useQuery({ queryKey: key, queryFn: () => fetchReviewFindings(reviewId) });
  const tourId = ws?.tour_id ?? null;
  const { data: row } = useQuery({
    queryKey: ["review-row", reviewId, tourId, lang],
    queryFn: () => fetchRow(reviewId, tourId as string, lang),
    enabled: !!tourId,
  });
  if (!ws) return <LoadState failed={isError} onRetry={() => refetch()} />;
  // A new text (saved draft, published) remounts the form with fresh state; no reset-in-effect (React Compiler rule).
  return (
    <WorkspaceForm key={`${ws.text_from}:${ws.text_sha}`} ws={ws} row={row ?? null} {...accessOf(role, ws)} queryKey={key}
      onChanged={async () => {
        await qc.invalidateQueries({ queryKey: ["review-queue"] });
        await refetch();
      }} />
  );
}

/** The before / after of the confirm step: the review's version (the queue row) against the saved text. */
function changesOf(row: ReviewItem | null, ws: ReviewWorkspace) {
  const before = row?.raw ?? null;
  if (!before) return { days: null, fields: [] };
  return {
    days: dayChanges(fieldText(before.aa_itineraries), fieldText(ws.fields.aa_itineraries)),
    fields: fieldChanges(before, ws.fields),
  };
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

/** The header's tour name: the queue row's, else the version's own name, else "Untitled tour". */
function tourName(row: ReviewItem | null, ws: ReviewWorkspace, untitled: string): string {
  return row?.name || String(ws.fields.aa_name || "") || untitled;
}

/** The inputs of the step bar and of Publish to Master. */
function stepInputOf(ws: ReviewWorkspace, dirty: boolean, mustFix: number, codes: string[], ticked: Set<string>,
  checks: boolean | null) {
  return {
    dirty, hasDraft: !!ws.draft, mustFix, attest: ws.human_attest_publish, confirmed: codes.every((c) => ticked.has(c)),
    checksPassed: checks === true || ws.draft?.checks_passed === true,
  };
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
          <PlainFields ws={ws} plain={ed.plain} readOnly={readOnly} keyOf={links.keyOf} activeKey={links.activeKey}
            onSelect={links.onSelect} onChange={ed.setPlainField} />
        </>
      )}
      {tab === "source" && <ClaimChecks reviewId={ws.review_id} canLabel={canLabel} />}
    </div>
  );
}

function toggled(s: Set<string>, c: string, on: boolean): Set<string> {
  const next = new Set(s);
  if (on) next.add(c);
  else next.delete(c);
  return next;
}

function WorkspaceForm({ ws, row, readOnly, canLabel, mayPublish, onChanged, queryKey }: {
  ws: ReviewWorkspace; row: ReviewItem | null; readOnly: boolean; canLabel: boolean; mayPublish: boolean;
  onChanged: () => Promise<void>; queryKey: readonly unknown[];
}) {
  const t = useT(W);
  const td = useT(D);
  const tm = useT(M);
  const toast = useToast();
  const router = useRouter();
  const { confirm, confirmDialog } = useConfirm();
  const ed = useWorkspaceEdits(ws, td("reasonDefault"));
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [tab, setTab] = useState<WorkspaceTab>("days");
  const [showAll, setShowAll] = useState(false);
  const [dialog, setDialog] = useState(false);
  const act = useReviewActions(ws, onChanged, queryKey);
  const fnav = useFindingNav(ws, ed, showAll, setTab, setShowAll);
  useUnloadGuard(ed.dirty);

  const mustFix = ws.findings.filter((f) => f.severity === "block").length;
  const codes = confirmCodes(ws.findings);
  const stepIn = stepInputOf(ws, ed.dirty, mustFix, codes, ticked, act.checks);
  const block = publishBlock(stepIn);
  const itinFindings = ws.findings.filter((f) => f.field === "aa_itineraries").length;
  const links: EditorLinks = {
    keyOf: fnav.keyOf, activeKey: fnav.activeKey, onSelect: (k) => fnav.select(k, true), register: fnav.register,
  };

  async function back() {
    const leave = !ed.dirty || await confirm({ title: t("leaveTitle"), body: t("leaveBody"), confirmLabel: t("leaveConfirm"),
      cancelLabel: t("cancel"), destructive: true });
    if (leave) router.push("/admin/review");
  }

  function save() {
    if (!ed.reasonOk) return toast.error(td("reasonShort"));
    const body: Record<string, unknown> = {};
    for (const f of ed.changedPlain) body[f] = draftToPatchValue(f, ed.plain[f]);
    return act.save(draftFields(ws, ed.bodies, body, ed.heads), ed.reason.trim());
  }

  async function publish() {
    if (await act.publish(ticked)) setDialog(false);
  }

  const diff = changesOf(row, ws);
  return (
    <PageFrame variant="split">
      {confirmDialog}
      <WorkspaceHeader ws={ws} name={tourName(row, ws, tm("untitledTour"))}
        country={row?.country || null} readOnly={readOnly} navCount={fnav.nav.length} activeIndex={fnav.activeIndex}
        onPrev={() => fnav.step(-1)} onNext={() => fnav.step(1)} onBack={back} tab={tab} onTab={setTab}
        dayFindings={itinFindings} fieldFindings={ws.findings.length - itinFindings} />
      <PageFrameBody style={{ flex: 1 }}>
        <TabBody tab={tab} ws={ws} ed={ed} readOnly={readOnly} canLabel={canLabel} links={links} showAll={showAll}
          onToggleAll={() => setShowAll((v) => !v)} />
      </PageFrameBody>
      {!readOnly && (
        <ActionBar steps={stepStates(stepIn)} attest={ws.human_attest_publish} reason={ed.reason} reasonOk={ed.reasonOk}
          onReason={ed.setReason} dirtyCount={ed.dirtyCount} draftVersion={ws.draft?.version_num ?? null} busy={act.busy}
          canSave={act.busy === null && ed.dirty && ed.reasonOk} onSave={save} mayPublish={mayPublish} block={block}
          mustFix={mustFix} onReview={() => setDialog(true)} />
      )}
      {dialog && (
        <PublishDialog open onClose={() => setDialog(false)} ws={ws} days={diff.days} fields={diff.fields} codes={codes}
          ticked={ticked} block={block} busy={act.busy} onPublish={publish} onChecks={(id) => act.runChecks(id)}
          onTick={(c, on) => setTicked((s) => toggled(s, c, on))} />
      )}
    </PageFrame>
  );
}

