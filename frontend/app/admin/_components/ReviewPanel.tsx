"use client";
// app/admin/_components/ReviewPanel.tsx — AA-1303: the one panel a person reviews a record in: Tenant content QA ›
// Compliance (frame "drawer") and Supply copy (frame "page"). Presentational: the page reads the record and its list, and
// passes what to show and what a move does.
//   reasons    why the record is here, always as text
//   evidence   buttons that scroll to and focus a section of `children` (an <EvidenceTarget>)
//   bar        the page's decisions, Previous / Next and the place in the list; at the bottom of the drawer or, on a
//              page, sticky at the bottom of the screen (above the phone navigation)
// Keys: J = next record, K = previous record (lib/reviewKeys.ts). Not in a text field, with a modifier, while a decision
// runs, or while another dialog is open. No key takes a decision.
// The Review Queue keeps its own workspace: there J / K move between the findings of one tour.

import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { navKey } from "@/lib/reviewKeys";
import {
  Button, Drawer, Eyebrow, K, RADIUS, SPACE, TYPE, isTopDialog, useIsPhone, useT,
} from "../../_kit";
import { RP } from "./reviewPanel.messages";

export interface EvidenceLink { label: string; targetId: string }

export interface ReviewPanelProps {
  frame: "drawer" | "page";
  title: ReactNode;
  /** Why the record is here, in words. */
  reasons?: ReactNode;
  evidence?: readonly EvidenceLink[];
  children: ReactNode;
  /** The place in the list: `index` from 0, -1 for a record that is not in it. Null: no list, so no Previous / Next. */
  position: { index: number; total: number } | null;
  /** Null at the end of the list. */
  onPrev: (() => void) | null;
  onNext: (() => void) | null;
  decisions?: ReactNode;
  /** A decision or a move is running: Previous, Next and the keys wait. */
  busy?: boolean;
  /** The drawer's way to close. */
  onClose?: () => void;
  testId?: string;
}

/** A section an evidence button leads to. */
export function EvidenceTarget({ id, name, children }: { id: string; name: string; children: ReactNode }) {
  return (
    <div id={id} role="region" aria-label={name} tabIndex={-1} style={{ minWidth: 0, scrollMarginTop: SPACE["2xl"] }}>
      {children}
    </div>
  );
}

function showEvidence(id: string) {
  const el = document.getElementById(id);
  el?.scrollIntoView({ block: "start" });
  el?.focus({ preventScroll: true });
}

/** True when a key pressed now is meant for this panel, not for a dialog above it. */
function hasTheKeys(frame: ReviewPanelProps["frame"], inside: HTMLElement | null): boolean {
  if (frame === "page") return !document.querySelector('[role="dialog"], [role="alertdialog"]');
  const drawer = inside?.closest('[role="dialog"]');
  return !!drawer && isTopDialog(drawer);
}

/** J / K on the window; the listener is added once and calls the latest handler. Returns the ref of the panel's body. */
function useRecordKeys({ frame, onPrev, onNext, busy }: Pick<ReviewPanelProps, "frame" | "onPrev" | "onNext" | "busy">) {
  const body = useRef<HTMLDivElement>(null);
  const handler = useRef<(e: KeyboardEvent) => void>(() => {});
  useEffect(() => {
    handler.current = (e) => {
      const dir = navKey(e, e.target as HTMLElement | null);
      if (dir === null || busy || !hasTheKeys(frame, body.current)) return;
      e.preventDefault();
      (dir === 1 ? onNext : onPrev)?.();
    };
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => handler.current(e);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return body;
}

function Moves({ position, onPrev, onNext, busy }: {
  position: { index: number; total: number }; onPrev: (() => void) | null; onNext: (() => void) | null; busy: boolean;
}) {
  const t = useT(RP);
  const phone = useIsPhone();
  const { index, total } = position;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center" }}>
      <Button size="sm" variant="secondary" disabled={busy || !onPrev} onClick={() => onPrev?.()}>
        <ChevronLeft size={13} aria-hidden /> {t("previous")}
      </Button>
      <Button size="sm" variant="secondary" disabled={busy || !onNext} onClick={() => onNext?.()}>
        {t("next")} <ChevronRight size={13} aria-hidden />
      </Button>
      <span data-testid="review-position" style={{ fontSize: TYPE.caption, color: K.body, whiteSpace: "nowrap" }}>
        {index < 0 ? t("waiting", total) : t("position", index + 1, total)}
      </span>
      {!phone && <span style={{ fontSize: TYPE.caption, color: K.muted, whiteSpace: "nowrap" }}>{t("keys")}</span>}
    </div>
  );
}

function Bar({ position, onPrev, onNext, decisions, busy }: Pick<ReviewPanelProps, "position" | "onPrev" | "onNext" | "decisions" | "busy">) {
  const t = useT(RP);
  return (
    <div role="group" aria-label={t("bar")} data-testid="review-panel-bar"
      style={{ display: "flex", flex: 1, flexWrap: "wrap", gap: `${SPACE.sm} ${SPACE.lg}`, alignItems: "center", minWidth: 0 }}>
      {decisions}
      {position && <Moves position={position} onPrev={onPrev} onNext={onNext} busy={!!busy} />}
    </div>
  );
}

function Reasons({ reasons, evidence }: Pick<ReviewPanelProps, "reasons" | "evidence">) {
  const t = useT(RP);
  if (!reasons && !evidence?.length) return null;
  return (
    <div data-testid="review-reasons" style={{ marginBottom: SPACE.lg, fontSize: TYPE.small, color: K.body, overflowWrap: "anywhere" }}>
      {reasons && <Eyebrow as="h3" style={{ marginBottom: SPACE.xs }}>{t("why")}</Eyebrow>}
      {reasons}
      {!!evidence?.length && (
        <div role="group" aria-label={t("evidence")} style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, marginTop: SPACE.sm }}>
          {evidence.map((e) => (
            <Button key={e.targetId} size="sm" variant="ghost" onClick={() => showEvidence(e.targetId)}>{e.label}</Button>
          ))}
        </div>
      )}
    </div>
  );
}

const pageTitle: React.CSSProperties = {
  fontSize: TYPE.caption, fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase", color: K.muted,
  margin: `0 0 ${SPACE.md}`,
};

/** The bar of a page: it stays at the bottom of the screen while any part of the panel is in view. The page frame's bottom
 *  padding keeps it above the phone navigation (a sticky element stops at that padding), as for review/ActionBar.tsx. */
const pageBar: React.CSSProperties = {
  position: "sticky", bottom: 0, zIndex: 4, display: "flex", background: K.card, border: `1px solid ${K.line}`,
  borderRadius: RADIUS.lg, boxShadow: K.elev2, padding: SPACE.md, marginTop: SPACE.lg,
};

export function ReviewPanel(props: ReviewPanelProps) {
  const { frame, title, children, position, decisions, onClose, testId } = props;
  const body = useRecordKeys(props);
  const bar = position || decisions ? <Bar {...props} /> : undefined;
  const content = (
    <div ref={body} style={{ minWidth: 0 }}>
      <Reasons reasons={props.reasons} evidence={props.evidence} />
      {children}
    </div>
  );
  if (frame === "drawer") {
    return <Drawer open onClose={() => onClose?.()} title={title} footer={bar} testId={testId}>{content}</Drawer>;
  }
  return (
    <section data-testid={testId} style={{ marginTop: SPACE.lg, minWidth: 0 }}>
      <h2 style={pageTitle}>{title}</h2>
      {content}
      {bar && <div style={pageBar}>{bar}</div>}
    </section>
  );
}
