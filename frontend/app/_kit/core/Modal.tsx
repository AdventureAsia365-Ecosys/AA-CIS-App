// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/Modal.tsx
// AA-662 — centered modal for confirm / destructive actions.
//
// Controlled: parent owns `open`. Renders nothing when closed. Clicking the backdrop or pressing
// Escape calls onClose. `ConfirmModal` is the common confirm/destructive case built on Modal.
//
// AA-994 S4a: ConfirmModal absorbed AA-Booking's `ConfirmDialog` (one confirm dialog in every app): the Figma layout
// (a round icon at the left, the title and the message beside it, a footer band with Cancel + the action, no header
// bar), an optional reason field (`reason`, `required` blocks the action until one is typed; onConfirm receives the
// trimmed text), an inline `error`, "Working…" while `busy`, and no closing while busy. Booking's prop names are
// accepted as aliases (`message` = `body`, `danger` = `destructive`), so `ConfirmDialog` becomes a plain alias.
//
// AA-1008 (S6f) — `pinFooter`: the long-form dialog of AA-Partner's stage engine (S262, AA-957 live at 390 and 1440 px)
// moved into the kit. The title and the footer (a confirm step and the buttons) stay in view and only the body between
// them scrolls, with a "more below" cue (`moreLabel`) while there is more under the fold (one scroll area, never one in
// another). Under 480 px of window height (a phone held sideways) the whole box scrolls instead and the footer is
// compact, so the body is never squeezed to a sliver. The layout needs a fallback declaration (90vh before dvh) and a
// media query, so it is CSS: the kit's own style element (MODAL_CSS, hoisted once like ShellStyles), keyed on
// `data-kit-modal` (box / body / footer). `initialFocus` focuses the first control of the body (else the footer) on open;
// `bodyTestId` names the scrolling body.
//
// AA-1217 (S300 UI audit P0-07 / M11 / P2-08) — ConfirmModal v2 and `useConfirm()`. A confirm names the object and the
// consequence: `object` (the tenant, tour or photo, with an optional `objectLabel`) is shown in its own band under the
// title, `consequence` (what happens next) in its own line under the body, so a dialog never reads "Are you sure?"
// alone. `reason.multiline: false` asks for a one-line value (a name) instead of a textarea. `useConfirm()` replaces the
// browser's `window.confirm` / `prompt`: `const { confirm, confirmDialog } = useConfirm()`, render `{confirmDialog}`
// once, then `if (!(await confirm({ title, object, consequence }))) return;` (null on Cancel, else `{ reason }`).

import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, Info, X } from "lucide-react";
import { Button } from "./primitives";
import { Field, Input, Textarea } from "./FormControls";
import { K, TYPE, RADIUS, sans, serif, SPACE, space } from "./tokens";
import { KIT_MESSAGES } from "./kit.messages";
import { useT } from "./useI18n";

export const MODAL_CSS = `[data-kit-modal="box"][data-pin-footer] { display: flex; flex-direction: column; overflow: hidden; max-height: 90vh; max-height: min(90vh, calc(100dvh - 32px)); }
[data-kit-modal="box"][data-pin-footer] > [data-kit-modal="body"] { flex: 1 1 auto; min-height: 0; overflow-y: auto; }
[data-kit-modal="box"][data-pin-footer] > [data-kit-modal="footer"] { flex: none; display: grid; gap: 10px; padding: 12px 20px 16px; }
@media (max-height: 479px) {
  [data-kit-modal="box"][data-pin-footer] { overflow-y: auto; }
  [data-kit-modal="box"][data-pin-footer] > [data-kit-modal="body"] { flex: none; overflow-y: visible; }
  [data-kit-modal="box"][data-pin-footer] > [data-kit-modal="footer"] { gap: 6px; padding: 8px 20px 10px; }
}`;

export function ModalStyles() {
  return <style href="aa-kit-modal" precedence="default">{MODAL_CSS}</style>;
}

/** More content below the fold of `node` (a 4 px tolerance). Pure. */
export function moreBelow(node: { scrollHeight: number; scrollTop: number; clientHeight: number } | null): boolean {
  return !!node && node.scrollHeight - node.scrollTop - node.clientHeight > 4;
}

/** The "more below" cue of a pinned-footer Modal: follows the body (and, on a short window, the box) as it scrolls or
 *  changes size. The observer reports once on observe, so nothing is set during the effect itself. */
function useMoreBelow(enabled: boolean, box: React.RefObject<HTMLDivElement | null>, body: React.RefObject<HTMLDivElement | null>) {
  const [more, setMore] = useState(false);
  useEffect(() => {
    const el = body.current;
    const frame = box.current;
    if (!enabled || !el || typeof ResizeObserver === "undefined") return;
    const measure = () => setMore(moreBelow(el) || moreBelow(frame));
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    if (frame) observer.observe(frame);
    if (el.firstElementChild) observer.observe(el.firstElementChild);
    el.addEventListener("scroll", measure, { passive: true });
    frame?.addEventListener("scroll", measure, { passive: true });
    return () => {
      observer.disconnect();
      el.removeEventListener("scroll", measure);
      frame?.removeEventListener("scroll", measure);
    };
  }, [enabled, box, body]);
  return more;
}

export function Modal({
  open,
  onClose,
  title,
  children,
  footer,
  width = 460,
  ariaLabel,
  testId,
  footerStyle,
  pinFooter = false,
  moreLabel,
  initialFocus = false,
  bodyTestId,
}: {
  open: boolean;
  onClose: () => void;
  title?: React.ReactNode;
  children: React.ReactNode;
  footer?: React.ReactNode;
  width?: number;
  /** Accessible name of the dialog when it has no string `title`. */
  ariaLabel?: string;
  /** On the dialog box (body and footer). */
  testId?: string;
  footerStyle?: CSSProperties;
  /** AA-1008: the title and footer stay in view, only the body scrolls (the whole box under 480 px of height). */
  pinFooter?: boolean;
  /** With pinFooter: the "more below" cue's words; no cue without them. */
  moreLabel?: string;
  /** Focus the first control of the body (else of the footer) when the dialog opens. */
  initialFocus?: boolean;
  /** On the body (the scrolling region with pinFooter). */
  bodyTestId?: string;
}) {
  const t = useT(KIT_MESSAGES);
  const boxRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const footerRef = useRef<HTMLDivElement>(null);
  const more = useMoreBelow(open && pinFooter && !!moreLabel, boxRef, bodyRef);
  useEffect(() => {
    if (!open) return;
    // AA-1217: capture phase + stopPropagation, so Escape closes only this dialog and not the Drawer under it (a
    // confirm opened from a drawer used to close both).
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      onClose();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [open, onClose]);
  useEffect(() => {
    if (!open || !initialFocus) return;
    const control = "select, input, textarea, button";
    (bodyRef.current?.querySelector<HTMLElement>(control) ?? footerRef.current?.querySelector<HTMLElement>(control))?.focus();
  }, [open, initialFocus]);

  if (!open) return null;

  return (
    <div
      onClick={onClose}
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 10000,
        background: "rgba(31,41,51,0.45)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: SPACE.xl,
        fontFamily: sans,
      }}
    >
      {pinFooter && <ModalStyles />}
      <div
        ref={boxRef}
        onClick={(e) => e.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label={ariaLabel ?? (typeof title === "string" ? title : undefined)}
        data-testid={testId}
        data-kit-modal="box"
        data-pin-footer={pinFooter ? "" : undefined}
        style={{
          width,
          maxWidth: "100%",
          // pinFooter: the box's height and scrolling are MODAL_CSS's (a 90vh fallback before dvh, a media query).
          ...(pinFooter ? {} : { maxHeight: "90vh", overflow: "auto" }),
          background: K.card,
          borderRadius: RADIUS.lg,
          border: `1px solid ${K.line}`,
          boxShadow: "0 20px 60px rgba(0,0,0,0.25)",
        }}
      >
        {title != null && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: SPACE.md,
              padding: `${SPACE.lg} ${space(5)}`,
              borderBottom: `1px solid ${K.line}`,
            }}
          >
            <div style={{ fontFamily: serif, fontSize: TYPE.h2, fontWeight: 600, color: K.ink }}>
              {title}
            </div>
            <button
              onClick={onClose}
              aria-label={t("close")}
              style={{
                border: "none",
                background: "transparent",
                color: K.muted2,
                cursor: "pointer",
                padding: 0,
                lineHeight: 0,
              }}
            >
              <X size={18} />
            </button>
          </div>
        )}
        <div
          ref={bodyRef}
          data-kit-modal="body"
          data-testid={bodyTestId}
          style={{ padding: "18px 20px", fontSize: TYPE.body, color: K.body, lineHeight: 1.5, position: pinFooter ? "relative" : undefined }}
        >
          {pinFooter ? <div>{children}</div> : children}
          {pinFooter && more && moreLabel && (
            <div
              aria-hidden="true"
              data-testid="kit-modal-more"
              style={{
                position: "sticky",
                bottom: -18,
                marginTop: SPACE.xs,
                padding: "18px 0 4px",
                textAlign: "center",
                fontSize: TYPE.caption,
                color: K.muted,
                background: `linear-gradient(to bottom, transparent, ${K.card} 60%)`,
                pointerEvents: "none",
              }}
            >
              ↓ {moreLabel}
            </div>
          )}
        </div>
        {footer && (
          <div
            ref={footerRef}
            data-kit-modal="footer"
            style={
              pinFooter
                ? { borderTop: `1px solid ${K.line}`, ...footerStyle }
                : {
                    display: "flex",
                    justifyContent: "flex-end",
                    gap: SPACE.sm,
                    padding: "14px 20px",
                    borderTop: `1px solid ${K.line}`,
                    ...footerStyle,
                  }
            }
          >
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}

/** The free-text field of a ConfirmModal. `multiline: false` (AA-1217) is a one-line Input (a name), else a Textarea. */
export type ConfirmReason = {
  label: string; required?: boolean; placeholder?: string; maxLength?: number; multiline?: boolean;
  /** A typed text shorter than this (trimmed) blocks the action. */
  minLength?: number;
  /** The text the field starts with each time the dialog opens (default empty). */
  initial?: string;
};

/** What a confirm says (AA-1217 v2): the props of ConfirmModal without its open / close / busy wiring. */
export type ConfirmContent = {
  title: string;
  /** What happens; name the entity ("Retire tour Angkor at Dawn"). `message` is the same (Booking name). */
  body?: React.ReactNode;
  message?: React.ReactNode;
  /** AA-1217: the object the action is on ("Acme Travel"), shown in its own band under the title. */
  object?: React.ReactNode;
  /** AA-1217: the kind of object, a label before it ("Tenant"). */
  objectLabel?: string;
  /** AA-1217: what happens next ("Its users cannot sign in until it is resumed."), its own line under the body. */
  consequence?: React.ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  /** Danger styling (red icon and action). `danger` is the same (Booking name). */
  destructive?: boolean;
  danger?: boolean;
  /** Ask for a reason; `required` blocks the action until one is typed; `maxLength` defaults to 2000. */
  reason?: ConfirmReason;
  testId?: string;
};

const NO_CLOSE = () => {};

export function ConfirmModal({
  open,
  onClose,
  onConfirm,
  title,
  body,
  message,
  object,
  objectLabel,
  consequence,
  confirmLabel,
  cancelLabel,
  destructive,
  danger,
  reason,
  busy = false,
  error,
  testId = "confirm-dialog",
}: ConfirmContent & {
  open: boolean;
  onClose: () => void;
  /** Receives the trimmed reason text ("" without a `reason` field). */
  onConfirm: (reason: string) => void;
  busy?: boolean;
  error?: string | null;
}) {
  const t = useT(KIT_MESSAGES);
  const isDanger = !!(destructive ?? danger);
  const [text, setText] = useReasonText(open, reason);
  const blocked = confirmBlocked(busy, reason, text);
  const submit = () => onConfirm(text.trim());
  return (
    <Modal
      open={open}
      onClose={busy ? NO_CLOSE : onClose}
      width={520}
      ariaLabel={title}
      testId={testId}
      initialFocus={reason?.multiline === false}
      footerStyle={{ flexWrap: "wrap", background: K.panel }}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            {cancelLabel ?? t("cancel")}
          </Button>
          <Button variant={isDanger ? "danger" : "primary"} onClick={submit} disabled={blocked}>
            {busy ? t("working") : (confirmLabel ?? t("confirm"))}
          </Button>
        </>
      }
    >
      <div style={{ display: "flex", gap: SPACE.lg, fontFamily: sans }}>
        <span
          aria-hidden="true"
          style={{
            display: "grid", placeItems: "center", width: 44, height: 44, flexShrink: 0, borderRadius: "50%",
            background: isDanger ? K.dangerSoft : K.accentTint, color: isDanger ? K.danger : K.accentDeep,
          }}
        >
          {isDanger ? <AlertTriangle size={20} /> : <Info size={20} />}
        </span>
        <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md, minWidth: 0, flex: 1 }}>
          <ConfirmText title={title} object={object} objectLabel={objectLabel} body={body ?? message}
            consequence={consequence} danger={isDanger} />
          {reason && (
            <ConfirmField reason={reason} text={text} onText={setText} onEnter={blocked ? NO_CLOSE : submit} />
          )}
          {error && <p role="alert" style={{ margin: 0, fontSize: TYPE.small, color: K.danger }}>{error}</p>}
        </div>
      </div>
    </Modal>
  );
}

/** The reason text of a ConfirmModal: empty (or `reason.initial`) each time the dialog opens (state adjusted during
 *  render, no effect). */
function useReasonText(open: boolean, reason: ConfirmReason | undefined): [string, (v: string) => void] {
  const initial = reason?.initial ?? "";
  const [text, setText] = useState(open ? initial : "");
  const [wasOpen, setWasOpen] = useState(open);
  if (wasOpen !== open) {
    setWasOpen(open);
    if (open) setText(initial);
  }
  return [text, setText];
}

/** The action is off while busy, while a required reason is empty, or while a typed one is under `minLength`. Pure. */
export function confirmBlocked(busy: boolean, reason: ConfirmReason | undefined, text: string): boolean {
  const typed = text.trim().length;
  if (busy || !reason) return busy;
  if (reason.required && !typed) return true;
  return typed > 0 && typed < (reason.minLength ?? 0);
}

/** The title, the object band (AA-1217), the body and the consequence line of a ConfirmModal. */
function ConfirmText({ title, object, objectLabel, body, consequence, danger }: {
  title: string; object?: React.ReactNode; objectLabel?: string; body?: React.ReactNode; consequence?: React.ReactNode;
  danger: boolean;
}) {
  const line: CSSProperties = { overflowWrap: "anywhere" };
  return (
    <div>
      <h2 style={{ margin: 0, fontSize: TYPE.h2, fontWeight: 600, color: K.ink, fontFamily: sans }}>{title}</h2>
      {object != null && (
        <div data-kit-confirm="object" style={{ ...line, marginTop: SPACE.sm, padding: "6px 10px", borderRadius: RADIUS.md,
          background: K.panel, border: `1px solid ${K.line}`, fontSize: TYPE.body, color: K.ink, fontWeight: 600 }}>
          {objectLabel && <span style={{ fontWeight: 400, color: K.muted, marginRight: 6 }}>{objectLabel}</span>}
          {object}
        </div>
      )}
      {body != null && <div style={{ ...line, marginTop: 6, fontSize: TYPE.body, color: K.body }}>{body}</div>}
      {consequence != null && (
        <p data-kit-confirm="consequence"
          style={{ ...line, margin: `${SPACE.sm} 0 0`, fontSize: TYPE.small, lineHeight: 1.45, color: danger ? K.danger : K.muted }}>
          {consequence}
        </p>
      )}
    </div>
  );
}

/** The reason field: the kit Field + Textarea (AA-994 S6a: focus / disabled states, aria-required), or one Input line
 *  where Enter confirms (AA-1217, `multiline: false`). */
function ConfirmField({ reason, text, onText, onEnter }: {
  reason: ConfirmReason; text: string; onText: (v: string) => void; onEnter: () => void;
}) {
  const common = {
    value: text, maxLength: reason.maxLength ?? 2000, placeholder: reason.placeholder, style: { width: "100%" },
  };
  return (
    <Field label={reason.label} required={reason.required}>
      {reason.multiline === false ? (
        <Input {...common} onChange={(e) => onText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); onEnter(); } }} />
      ) : (
        <Textarea {...common} rows={3} onChange={(e) => onText(e.target.value)} />
      )}
    </Field>
  );
}

/** The answer of `useConfirm()`: null when the dialog was cancelled, else the trimmed reason ("" without a field). */
export type ConfirmAnswer = { reason: string } | null;

/** AA-1217 — the kit's replacement for `window.confirm` / `window.prompt`: an awaitable ConfirmModal.
 *  `const { confirm, confirmDialog } = useConfirm();` render `{confirmDialog}` once in the component, then
 *  `const ok = await confirm({ title, object, consequence, destructive, reason })`; `ok` is null on Cancel, Escape or a
 *  backdrop click. One dialog at a time: a second call while one is open answers the first with null. The dialog is
 *  portalled to document.body, so it sits above a Drawer or a sliding panel (their transform would otherwise trap a
 *  fixed child) wherever `{confirmDialog}` is rendered; React events still bubble to where it is rendered. */
export function useConfirm(): {
  confirm: (content: ConfirmContent) => Promise<ConfirmAnswer>;
  confirmDialog: React.ReactNode;
} {
  const [pending, setPending] = useState<{ content: ConfirmContent; resolve: (a: ConfirmAnswer) => void } | null>(null);
  const confirm = useCallback((content: ConfirmContent) => new Promise<ConfirmAnswer>((resolve) => {
    setPending((prev) => {
      prev?.resolve(null);
      return { content, resolve };
    });
  }), []);
  const answer = (a: ConfirmAnswer) => {
    pending?.resolve(a);
    setPending(null);
  };
  const confirmDialog = pending && typeof document !== "undefined" ? createPortal(
    <ConfirmModal
      {...pending.content}
      open
      onClose={() => answer(null)}
      onConfirm={(reason) => answer({ reason })}
    />,
    document.body,
  ) : null;
  return { confirm, confirmDialog };
}
