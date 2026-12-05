"use client";
// app/admin/review/ReviewWorkspace.tsx
// AA-1376 (S305 UX rework) — one review of the Review Queue as a full-width page (/admin/review/[id]), replacing the
// 760 px drawer the tech lead found hard to read and use (S305): a sticky header (tour, progress, finding navigation,
// tabs), the days first (each day: source on the left, ONE highlighted editor on the right, its findings under it),
// the other fields and the source check behind their own tabs, and a sticky bottom bar that follows the steps
// fix -> save draft -> confirm -> publish. The confirm step shows the before / after of every changed day and field.
// The API is the same as the drawer's: GET findings, PUT draft (saveReviewDraft), POST publish; the queue row (GET
// review-queue?tour_id=) gives the name, the country and the AI text the diff starts from.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  AiNotice, Button, K, PageFrame, PageFrameBody, RADIUS, SPACE, Spinner, TYPE, useAdminIdentity, useConfirm, useLang,
  useT, useToast,
} from "../../_kit";
import { can } from "@/lib/rbac";
import { ActionBar } from "./ActionBar";
import { ClaimChecks } from "./ClaimChecks";
import { DayEditor, FindingRows, PreambleEditor, type EditorLinks } from "./DayEditor";
import { D } from "./days.messages";
import { M } from "./messages";
import { PlainFields } from "./PlainFields";
import { PublishDialog } from "./PublishDialog";
import { fetchReviewFindings, fetchReviewQueue } from "./reviewApi";
import { draftToPatchValue, mapRow, toDraft, type ReviewItem } from "./reviewModel";
import { useReviewActions } from "./useReviewActions";
import { W } from "./workspace.messages";
import { WorkspaceHeader, type WorkspaceTab } from "./WorkspaceHeader";
import {
  PREAMBLE, confirmCodes, draftFields, editedHeading, headingTitle, showPreamble, tourFindings,
  type ReviewDay, type ReviewWorkspace,
} from "@/lib/reviewDays";
import {
  PLAIN_FIELD_ORDER, cpToUnit, dayChanges, fieldChanges, fieldText, navFindings, publishBlock, relocateSpans, stepIndex,
  stepStates, type NavFinding,
} from "@/lib/reviewWorkspace";

/** The queue row of a review (name, country and the AI text of its version), looked up by its tour. */
async function fetchRow(reviewId: string, tourId: string, lang: "en" | "vi"): Promise<ReviewItem | null> {
  const res = await fetchReviewQueue({ status: "all", page: 1, pageSize: 50, tourId });
  const raw = (res.data ?? []).find((r) => String(r.id) === reviewId);
  return raw ? mapRow(raw, { untitledTour: "", unknownCountry: "", lang }) : null;
}

export function ReviewWorkspace({ reviewId }: { reviewId: string }) {
  const t = useT(W);
  const lang = useLang();
  const qc = useQueryClient();
  const { role } = useAdminIdentity();
  const key = useMemo(() => ["review-findings", reviewId], [reviewId]);
  const { data: ws, isLoading, isError, refetch } = useQuery({ queryKey: key, queryFn: () => fetchReviewFindings(reviewId) });
  const tourId = ws?.tour_id ?? null;
  const { data: row } = useQuery({
    queryKey: ["review-row", reviewId, tourId, lang],
    queryFn: () => fetchRow(reviewId, tourId as string, lang),
    enabled: !!tourId,
  });
  if (isLoading || (!ws && !isError)) {
    return (
      <PageFrame>
        <div role="status" style={{ display: "flex", gap: SPACE.sm, alignItems: "center", color: K.muted, fontSize: TYPE.small }}>
          <Spinner size={14} /> {t("loading")}
        </div>
      </PageFrame>
    );
  }
  if (isError || !ws) {
    return (
      <PageFrame>
        <div role="alert" style={{ fontSize: TYPE.small, color: K.danger, display: "flex", gap: SPACE.sm, alignItems: "center" }}>
          {t("loadFailed")} <Button variant="ghost" size="sm" onClick={() => refetch()}>{t("retry")}</Button>
        </div>
      </PageFrame>
    );
  }
  const canAct = can(role, "review.act");
  // A new text (saved draft, published) remounts the form with fresh state; no reset-in-effect (React Compiler rule).
  return (
    <WorkspaceForm
      key={`${ws.text_from}:${ws.text_sha}`}
      ws={ws}
      row={row ?? null}
      readOnly={!can(role, "content.write") || !!ws.draft_conflict}
      canLabel={canAct}
      mayPublish={canAct || can(role, "content.publish")}
      queryKey={key}
      onChanged={async () => {
        await qc.invalidateQueries({ queryKey: ["review-queue"] });
        await refetch();
      }}
    />
  );
}

/** The changed pieces only: an edit equal to the stored text is not a change. */
function changedOnly(ws: ReviewWorkspace, edits: Record<number, string>, titles: Record<number, string>) {
  const bodies: Record<number, string> = {};
  for (const [k, v] of Object.entries(edits)) {
    const i = Number(k);
    const stored = i === PREAMBLE ? ws.preamble : ws.days.find((d) => d.index === i)?.body;
    if (v !== stored) bodies[i] = v;
  }
  const heads: Record<number, string> = {};
  for (const [k, v] of Object.entries(titles)) {
    const d = ws.days.find((x) => x.index === Number(k));
    if (d && editedHeading(d, v) !== d.heading) heads[d.index] = v;
  }
  return { bodies, heads };
}

/** The days the page shows: those with a finding (body or heading) or an edit, or all of them. */
function shownDays(ws: ReviewWorkspace, showAll: boolean, edited: Set<number>): ReviewDay[] {
  if (showAll) return ws.days;
  const flagged = new Set(ws.findings.filter((f) => f.field === "aa_itineraries" && f.day_index != null).map((f) => f.day_index));
  return ws.days.filter((d) => d.findings > 0 || flagged.has(d.index) || edited.has(d.index));
}

/** Run `fn` after the next paint (a tab switch or a newly shown day is in the DOM by then). */
function afterPaint(fn: () => void) {
  requestAnimationFrame(() => requestAnimationFrame(fn));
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
  const original = useMemo(() => toDraft(ws.fields), [ws.fields]);
  const [plain, setPlain] = useState<Record<string, string>>(() => toDraft(ws.fields));
  const [edits, setEdits] = useState<Record<number, string>>({});
  const [titles, setTitles] = useState<Record<number, string>>({});
  const [reason, setReason] = useState<string>(() => ws.draft?.reason || td("reasonDefault"));
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const [tab, setTab] = useState<WorkspaceTab>("days");
  const [showAll, setShowAll] = useState(false);
  const [dialog, setDialog] = useState(false);
  const editors = useRef(new Map<string, HTMLTextAreaElement>());
  const act = useReviewActions(ws, onChanged, queryKey);

  const { bodies, heads } = changedOnly(ws, edits, titles);
  const changedPlain = PLAIN_FIELD_ORDER.filter((f) => (plain[f] ?? "") !== (original[f] ?? ""));
  const editedDays = new Set([...Object.keys(bodies), ...Object.keys(heads)].map(Number));
  const dirtyCount = editedDays.size + changedPlain.length;
  const dirty = dirtyCount > 0;
  const reasonOk = reason.trim().length >= 3 && reason.trim().length <= 500;
  const nav = useMemo(() => navFindings(ws.findings), [ws.findings]);
  const keyOf = useMemo(() => new Map(nav.map((n) => [n.finding, n.key])), [nav]);
  const activeIndex = nav.findIndex((n) => n.key === activeKey);
  const mustFix = ws.findings.filter((f) => f.severity === "block").length;
  const codes = confirmCodes(ws.findings);
  const stepIn = {
    dirty, hasDraft: !!ws.draft, mustFix, attest: ws.human_attest_publish, confirmed: codes.every((c) => ticked.has(c)),
    checksPassed: act.checks === true || ws.draft?.checks_passed === true,
  };
  const block = publishBlock(stepIn);
  const steps = stepStates(stepIn);

  // Leaving with unsaved edits: the browser asks on reload / close; Back to the queue asks in a kit dialog.
  useEffect(() => {
    if (!dirty) return;
    const onUnload = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", onUnload);
    return () => window.removeEventListener("beforeunload", onUnload);
  }, [dirty]);

  /** The span of a finding in the text as edited now (code points), for the selection. */
  function spanNow(n: NavFinding) {
    const f = n.finding;
    if (f.start == null || f.end == null) return null;
    const tg = n.target;
    if (tg.kind === "preamble") return relocateSpans(ws.preamble, edits[PREAMBLE] ?? ws.preamble, [{ start: f.start, end: f.end }])[0];
    if (tg.kind !== "body" && tg.kind !== "heading") return null;
    const d = ws.days.find((x) => x.index === tg.dayIndex);
    if (!d) return null;
    if (tg.kind === "body") return relocateSpans(d.body, edits[d.index] ?? d.body, [{ start: f.start, end: f.end }])[0];
    const rest = d.heading.slice(d.heading_prefix.length);
    const off = d.heading_prefix.length + (rest.length - rest.trimStart().length);
    const title0 = headingTitle(d);
    return relocateSpans(title0, titles[d.index] ?? title0, [{ start: f.start - off, end: f.end - off }])[0];
  }

  /** Show a finding: its tab, its day, its words in view with a ring; `focus` also selects them in the editor. */
  function select(keyName: string, focus: boolean) {
    const n = nav.find((x) => x.key === keyName);
    if (!n) return;
    setActiveKey(keyName);
    const tg = n.target;
    if (tg.kind === "field") {
      setTab("fields");
      afterPaint(() => {
        const el = document.getElementById(`rf-${tg.field}`);
        el?.scrollIntoView({ block: "center" });
        if (focus) el?.focus({ preventScroll: true });
      });
      return;
    }
    setTab("days");
    if ((tg.kind === "body" || tg.kind === "heading") && !shownDays(ws, false, editedDays).some((d) => d.index === tg.dayIndex)) {
      setShowAll(true);
    }
    afterPaint(() => {
      const slot = tg.kind === "body" ? `body:${tg.dayIndex}` : tg.kind === "heading" ? `title:${tg.dayIndex}`
        : tg.kind === "preamble" ? "preamble" : null;
      const area = slot ? editors.current.get(slot) ?? null : null;
      const mark = document.querySelector(`[data-mark="${CSS.escape(keyName)}"]`);
      (mark ?? area ?? document.getElementById("rv-tour"))?.scrollIntoView({ block: "center" });
      const sp = spanNow(n);
      if (focus && area) {
        area.focus({ preventScroll: true });
        if (sp) area.setSelectionRange(cpToUnit(area.value, sp.start), cpToUnit(area.value, sp.end));
      }
    });
  }

  function step(dir: 1 | -1) {
    const i = stepIndex(nav.length, activeIndex < 0 ? null : activeIndex, dir);
    if (i != null) select(nav[i].key, false);
  }

  // J / K move between findings when the focus is not in a text field (and no dialog is open).
  const keyHandler = useRef<(e: KeyboardEvent) => void>(() => {});
  useEffect(() => {
    keyHandler.current = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
      const k = e.key.toLowerCase();
      if (k !== "j" && k !== "k") return;
      const el = e.target as HTMLElement | null;
      if (el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))) return;
      if (document.querySelector('[role="dialog"], [role="alertdialog"]')) return;
      e.preventDefault();
      step(k === "j" ? 1 : -1);
    };
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => keyHandler.current(e);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  async function back() {
    if (dirty) {
      const ok = await confirm({ title: t("leaveTitle"), body: t("leaveBody"), confirmLabel: t("leaveConfirm"),
        cancelLabel: t("cancel"), destructive: true });
      if (!ok) return;
    }
    router.push("/admin/review");
  }

  function save() {
    if (!reasonOk) return toast.error(td("reasonShort"));
    const body: Record<string, unknown> = {};
    for (const f of changedPlain) body[f] = draftToPatchValue(f, plain[f]);
    return act.save(draftFields(ws, bodies, body, heads), reason.trim());
  }

  async function publish() {
    if (await act.publish(ticked)) setDialog(false);
  }

  const links: EditorLinks = {
    keyOf, activeKey, onSelect: (k) => select(k, true),
    register: (slot, el) => {
      if (el) editors.current.set(slot, el);
      else editors.current.delete(slot);
    },
  };
  const itinFindings = ws.findings.filter((f) => f.field === "aa_itineraries").length;
  const days = shownDays(ws, showAll, editedDays);
  const tour = tourFindings(ws.findings).map((finding) => ({ finding, key: keyOf.get(finding) ?? "", span: null, gone: false }));
  const before = row?.raw ?? null;
  const dayDiff = before ? dayChanges(fieldText(before.aa_itineraries), fieldText(ws.fields.aa_itineraries)) : null;
  const fieldDiff = before ? fieldChanges(before, ws.fields) : [];

  return (
    <PageFrame variant="split">
      {confirmDialog}
      <WorkspaceHeader ws={ws} name={row?.name || String(ws.fields.aa_name || "") || tm("untitledTour")}
        country={row?.country || null} readOnly={readOnly} navCount={nav.length} activeIndex={activeIndex}
        onPrev={() => step(-1)} onNext={() => step(1)} onBack={back} tab={tab} onTab={setTab}
        dayFindings={itinFindings} fieldFindings={ws.findings.length - itinFindings} />
      <PageFrameBody style={{ flex: 1 }}>
        <div role="tabpanel" aria-label={tab === "days" ? t("tabDays") : tab === "fields" ? t("tabFields") : t("tabSource")}
          style={{ display: "grid", gap: SPACE.lg, gridTemplateColumns: "minmax(0, 1fr)", maxWidth: 1600 }}>
          {tab === "days" && (
            <>
              {ws.draft_conflict && (
                <div role="status" style={{ fontSize: TYPE.small, padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: RADIUS.md,
                  background: K.amberSoft, color: K.ink }}>
                  {td("draftConflict", ws.draft_conflict.version_num, ws.draft_conflict.base_version_num)}
                </div>
              )}
              {tour.length > 0 && (
                <section id="rv-tour" style={{ border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, background: K.card,
                  padding: SPACE.lg }}>
                  <h3 style={{ margin: 0, fontSize: TYPE.h3, color: K.ink }}>{td("tourIssues")}</h3>
                  <FindingRows list={tour} activeKey={activeKey} onSelect={(k) => select(k, true)} />
                </section>
              )}
              {ws.notes.length > 0 && (
                <details style={{ fontSize: TYPE.small, color: K.body }}>
                  <summary style={{ cursor: "pointer", fontWeight: 600, color: K.ink }}>{`${td("aiNotes")} (${ws.notes.length})`}</summary>
                  <ul style={{ margin: `${SPACE.xs} 0 0`, paddingLeft: SPACE.lg }}>
                    {ws.notes.map((n, i) => <li key={i} style={{ overflowWrap: "anywhere" }}>{n}</li>)}
                  </ul>
                </details>
              )}
              <AiNotice />
              <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap" }}>
                <p style={{ margin: 0, flex: "1 1 320px", fontSize: TYPE.caption, color: K.muted }}>{td("daysHelp")}</p>
                {ws.days.length > 0 && (
                  <Button variant="ghost" size="sm" aria-pressed={showAll} onClick={() => setShowAll((v) => !v)}>
                    {showAll ? td("showFlagged") : td("showAll", ws.days.length)}
                  </Button>
                )}
              </div>
              {showPreamble(ws, edits) && (
                <PreambleEditor ws={ws} value={edits[PREAMBLE] ?? ws.preamble} edited={PREAMBLE in bodies} readOnly={readOnly}
                  links={links} onEdit={(v) => setEdits((e) => ({ ...e, [PREAMBLE]: v }))}
                  onUndo={() => setEdits((e) => withoutKey(e, PREAMBLE))} />
              )}
              {ws.days.length > 0 && days.length === 0 && (
                <p style={{ fontSize: TYPE.small, color: K.success, margin: 0 }}>{td("noDayToFix")}</p>
              )}
              {days.map((d) => (
                <DayEditor key={d.index} ws={ws} day={d} value={edits[d.index] ?? d.body}
                  title={titles[d.index] ?? headingTitle(d)} edited={editedDays.has(d.index)} readOnly={readOnly} links={links}
                  onEdit={(v) => setEdits((e) => ({ ...e, [d.index]: v }))}
                  onTitle={(v) => setTitles((e) => ({ ...e, [d.index]: v }))}
                  onUndo={() => {
                    setEdits((e) => withoutKey(e, d.index));
                    setTitles((e) => withoutKey(e, d.index));
                  }} />
              ))}
            </>
          )}
          {tab === "fields" && (
            <>
              <p style={{ margin: 0, fontSize: TYPE.caption, color: K.muted }}>{t("otherFieldsHelp")}</p>
              <PlainFields ws={ws} plain={plain} readOnly={readOnly} keyOf={keyOf} activeKey={activeKey}
                onSelect={(k) => select(k, true)} onChange={(f, v) => setPlain((d) => ({ ...d, [f]: v }))} />
            </>
          )}
          {tab === "source" && <ClaimChecks reviewId={ws.review_id} canLabel={canLabel} />}
        </div>
      </PageFrameBody>
      {!readOnly && (
        <ActionBar steps={steps} attest={ws.human_attest_publish} reason={reason} reasonOk={reasonOk} onReason={setReason}
          dirtyCount={dirtyCount} draftVersion={ws.draft?.version_num ?? null} busy={act.busy}
          canSave={act.busy === null && dirty && reasonOk} onSave={save} mayPublish={mayPublish} block={block}
          mustFix={mustFix} onReview={() => setDialog(true)} />
      )}
      {dialog && (
        <PublishDialog open onClose={() => setDialog(false)} ws={ws} days={dayDiff} fields={fieldDiff} codes={codes}
          ticked={ticked} block={block} busy={act.busy} onPublish={publish} onChecks={(id) => act.runChecks(id)}
          onTick={(c, on) => setTicked((s) => {
            const next = new Set(s);
            if (on) next.add(c);
            else next.delete(c);
            return next;
          })} />
      )}
    </PageFrame>
  );
}

function withoutKey(e: Record<number, string>, i: number): Record<number, string> {
  const next = { ...e };
  delete next[i];
  return next;
}
