"use client";
// app/admin/review/useFindingNav.ts — AA-1376 (S305 UX rework): moving between the findings of a review workspace.
// Every finding in reading order (lib/reviewWorkspace.navFindings); select() opens its tab (and shows its day when
// the day list is filtered), scrolls its words into view with a ring and, for a click in a findings list, focuses the
// editor and selects the words. Previous / next and the J / K keys (outside text fields, no dialog open) never move
// the focus, so a second J does not type a "j".

import { useEffect, useMemo, useRef, useState } from "react";
import { PREAMBLE, headingTitle, type ReviewDay, type ReviewFinding, type ReviewWorkspace, type Span } from "@/lib/reviewDays";
import {
  cpToUnit, fieldText, navFindings, relocateSpans, stepIndex, type FindingTarget, type NavFinding,
} from "@/lib/reviewWorkspace";
import type { CutPlace } from "@/lib/sentenceCut";
import { fieldSpan } from "@/lib/sourceCheck";
import type { WorkspaceEdits } from "./useWorkspaceEdits";
import type { WorkspaceTab } from "./WorkspaceHeader";

/** The days the page shows: those with a finding (body or heading) or an edit, or all of them. */
export function shownDays(ws: ReviewWorkspace, showAll: boolean, edited: Set<number>): ReviewDay[] {
  if (showAll) return ws.days;
  // a day whose last doubt was just answered stays in view, so its "Undo" does not disappear (AA-1428)
  const flagged = new Set([...ws.findings, ...(ws.kept ?? [])]
    .filter((f) => f.field === "aa_itineraries" && f.day_index != null).map((f) => f.day_index));
  return ws.days.filter((d) => d.findings > 0 || flagged.has(d.index) || edited.has(d.index));
}

/** The editor slot a finding sits in (DayEditor / PreambleEditor register their textareas under these names). */
function slotOf(tg: FindingTarget): string | null {
  switch (tg.kind) {
    case "body": return `body:${tg.dayIndex}`;
    case "heading": return `title:${tg.dayIndex}`;
    case "preamble": return "preamble";
    case "field": return `field:${tg.field}`;
    default: return null;
  }
}

function one(original: string, edited: string, start: number, end: number): Span | null {
  return relocateSpans(original, edited, [{ start, end }])[0];
}

/** A heading finding's span in the title as edited now (the API's span counts from the start of the heading). */
function titleSpan(d: ReviewDay, edited: string | undefined, start: number, end: number): Span | null {
  const rest = d.heading.slice(d.heading_prefix.length);
  const off = d.heading_prefix.length + (rest.length - rest.trimStart().length);
  const title0 = headingTitle(d);
  return one(title0, edited ?? title0, start - off, end - off);
}

/** A plain field's finding in its text box as edited now. */
function fieldSpanNow(ws: ReviewWorkspace, f: ReviewFinding, edited: string | undefined): Span | null {
  const at = fieldSpan(ws, f);
  const stored = fieldText(ws.fields[f.field]);
  return at && one(stored, edited ?? stored, at.start, at.end);
}

/** The span of a finding in the text as edited now (code points), for the selection. */
export function spanNow(ws: ReviewWorkspace, n: NavFinding,
  { edits, titles, plain }: Pick<WorkspaceEdits, "edits" | "titles" | "plain">): Span | null {
  if (n.target.kind === "field") return fieldSpanNow(ws, n.finding, plain[n.target.field]);
  const { start, end } = n.finding;
  const tg = n.target;
  if (start == null || end == null) return null;
  if (tg.kind === "preamble") return one(ws.preamble, edits[PREAMBLE] ?? ws.preamble, start, end);
  const d = "dayIndex" in tg ? ws.days.find((x) => x.index === tg.dayIndex) : undefined;
  if (!d) return null;
  return tg.kind === "body" ? one(d.body, edits[d.index] ?? d.body, start, end) : titleSpan(d, titles[d.index], start, end);
}

type KeyTarget = { tagName?: string; isContentEditable?: boolean } | null;

/** A key typed into a text field (or an editable element) belongs to that field. */
function inTextField(target: KeyTarget): boolean {
  if (!target) return false;
  return !!target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName ?? "");
}

const NAV_KEYS: Record<string, 1 | -1> = { j: 1, k: -1 };

/** J (next) or K (previous) pressed on the page itself, else null. */
export function navKey(e: Pick<KeyboardEvent, "key" | "altKey" | "ctrlKey" | "metaKey" | "defaultPrevented">,
  target: KeyTarget): 1 | -1 | null {
  if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || inTextField(target)) return null;
  return NAV_KEYS[e.key.toLowerCase()] ?? null;
}

/** Run `fn` after the next paint (a tab switch or a newly shown day is in the DOM by then). */
function afterPaint(fn: () => void) {
  requestAnimationFrame(() => requestAnimationFrame(fn));
}

function showField(field: string, focus: boolean) {
  const el = document.getElementById(`rf-${field}`);
  el?.scrollIntoView({ block: "center" });
  if (focus) el?.focus({ preventScroll: true });
}

function showInText(key: string, area: HTMLTextAreaElement | null, span: Span | null, focus: boolean) {
  const mark = document.querySelector(`[data-mark="${CSS.escape(key)}"]`);
  (mark ?? area ?? document.getElementById("rv-tour"))?.scrollIntoView({ block: "center" });
  if (!focus || !area) return;
  area.focus({ preventScroll: true });
  if (span) area.setSelectionRange(cpToUnit(area.value, span.start), cpToUnit(area.value, span.end));
}

function showWords(area: HTMLTextAreaElement | null, words: string | undefined) {
  area?.scrollIntoView({ block: "center" });
  area?.focus({ preventScroll: true });
  const at = words ? area?.value.indexOf(words) ?? -1 : -1;
  if (at >= 0) area?.setSelectionRange(at, at + words!.length);
}

export function useFindingNav(ws: ReviewWorkspace, ed: WorkspaceEdits, showAll: boolean,
  setTab: (t: WorkspaceTab) => void, setShowAll: (v: boolean) => void) {
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const editors = useRef(new Map<string, HTMLTextAreaElement>());
  const nav = useMemo(() => navFindings(ws.findings), [ws.findings]);
  const keyOf = useMemo(() => new Map(nav.map((n) => [n.finding, n.key])), [nav]);
  const activeIndex = nav.findIndex((n) => n.key === activeKey);

  function select(key: string, focus: boolean) {
    const n = nav.find((x) => x.key === key);
    if (!n) return;
    setActiveKey(key);
    const tg = n.target;
    if (tg.kind === "field") {
      setTab("fields");
      afterPaint(() => {
        const span = spanNow(ws, n, ed);
        if (span) showInText(key, editors.current.get(`field:${tg.field}`) ?? null, span, focus);
        else showField(tg.field, focus);
      });
      return;
    }
    setTab("days");
    const hidden = "dayIndex" in tg && !shownDays(ws, showAll, ed.editedDays).some((d) => d.index === tg.dayIndex);
    if (hidden) setShowAll(true);
    const slot = slotOf(tg);
    afterPaint(() => showInText(key, slot ? editors.current.get(slot) ?? null : null, spanNow(ws, n, ed), focus));
  }

  /** Opens a place of the text (a tab, a day that may be filtered out, its title or its text) with `words` selected, for
   * an edit by hand. */
  function goTo(place: Pick<CutPlace, "field" | "day_index" | "part">, words?: string) {
    const inDays = place.field === "aa_itineraries";
    setTab(inDays ? "days" : "fields");
    if (inDays && place.day_index != null) setShowAll(true);
    const inDay = place.day_index == null ? "preamble" : `${place.part === "heading" ? "title" : "body"}:${place.day_index}`;
    const slot = inDays ? inDay : `field:${place.field}`;
    afterPaint(() => showWords(editors.current.get(slot) ?? null, words));
  }

  function step(dir: 1 | -1) {
    const i = stepIndex(nav.length, activeIndex < 0 ? null : activeIndex, dir);
    if (i != null) select(nav[i].key, false);
  }

  // The listener is added once; it calls the latest handler (state changes every render).
  const handler = useRef<(e: KeyboardEvent) => void>(() => {});
  useEffect(() => {
    handler.current = (e: KeyboardEvent) => {
      const dir = navKey(e, e.target as HTMLElement | null);
      if (dir == null || document.querySelector('[role="dialog"], [role="alertdialog"]')) return;
      e.preventDefault();
      step(dir);
    };
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => handler.current(e);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const register = (slot: string, el: HTMLTextAreaElement | null) => {
    if (el) editors.current.set(slot, el);
    else editors.current.delete(slot);
  };
  return { nav, keyOf, activeKey, activeIndex, select, goTo, step, register };
}
