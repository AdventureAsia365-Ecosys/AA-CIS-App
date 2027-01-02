// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/AccountMenu.tsx
// AA-1297 — the account menu of the kit top bar: the avatar and the name, and a panel with the name, its line, the
// app's actions, the top bar's switches on a phone (`switches`) and the app's `extra`. Only the actions are in role="menu"
// (a menu holds menu items only); Tab goes on to the rest. Opening it moves
// the focus to the first action, the arrow keys, Home and End move between them, and Esc or a pick gives the focus
// back to the button. A press or a focus outside closes it.

import { useCallback, useEffect, useId, useRef, useState, type CSSProperties, type FocusEvent, type KeyboardEvent, type ReactNode } from "react";
import { ArrowUpRight, ChevronDown } from "lucide-react";
import type { ShellAccount, ShellAction } from "./appShell";
import { APP_SHELL_MESSAGES } from "./appShell.messages";
import { BUTTON_CLASS, ListButton, Pressable, rovingTarget } from "./Buttons";
import { SkeletonBar, SkeletonStyle } from "./primitives";
import { RECORD_MESSAGES } from "./record.messages";
import { ItemLink } from "./SideNav";
import { K, RADIUS, SPACE, TYPE, sans, serif } from "./tokens";
import { useT } from "./useI18n";

const ITEM = '[role="menuitem"]';

/** Open or not, and every way the panel closes. `close` gives the focus back to the button. */
function useAccountPanel() {
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => {
    setOpen(false);
    button.current?.focus();
  }, []);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!wrap.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    wrap.current?.querySelector<HTMLElement>(ITEM)?.focus();
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open, close]);

  // No relatedTarget: the window lost the focus, or a press on something that takes none (onDown's case).
  const onBlur = (e: FocusEvent) => {
    if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) setOpen(false);
  };
  return { open, toggle: () => setOpen((v) => !v), close, wrap, button, onBlur };
}

function moveFocus(e: KeyboardEvent<HTMLElement>) {
  const items = [...e.currentTarget.querySelectorAll<HTMLElement>(ITEM)];
  const next = rovingTarget(items.map(() => ({})), items.indexOf(document.activeElement as HTMLElement), e.key);
  if (next === null) return;
  e.preventDefault();
  items[next]?.focus();
}

export function AccountMenu({ account, switches, testId }: {
  account: ShellAccount;
  /** Under the actions: the switches the top bar has no room for (ShellTopbar). Their wrapper is theirs: it may be hidden. */
  switches?: ReactNode;
  testId?: string;
}) {
  const t = useT(APP_SHELL_MESSAGES);
  const panelId = useId();
  const { open, toggle, close, wrap, button, onBlur } = useAccountPanel();
  const { name, detail, actions, extra } = account;
  return (
    <div ref={wrap} onBlur={onBlur} style={{ position: "relative" }}>
      <Pressable
        ref={button}
        display="inline"
        testId={testId}
        onClick={toggle}
        aria-label={name ? t("accountMenuFor", name) : t("accountMenu")}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        style={{
          gap: SPACE.sm, padding: `${SPACE.xs} ${SPACE.sm} ${SPACE.xs} ${SPACE.xs}`, borderRadius: RADIUS.pill,
          border: `1px solid ${K.line}`, background: K.card, fontFamily: sans,
        }}
      >
        <Identity account={account} />
        <ChevronDown size={14} style={{ color: K.muted2 }} />
      </Pressable>
      {open && (
        <div id={panelId} data-testid={testId && `${testId}-panel`} style={PANEL_STYLE}>
          <div style={{ padding: `${SPACE.sm} ${SPACE.md}`, borderBottom: `1px solid ${K.line}` }}>
            <div style={{ ...ONE_LINE, fontSize: TYPE.small, fontWeight: 600, color: K.ink, fontFamily: serif }}>{name}</div>
            {detail && (
              <div data-testid={testId && `${testId}-detail`} style={{ fontSize: TYPE.caption, color: K.muted, overflowWrap: "anywhere" }}>{detail}</div>
            )}
          </div>
          <div role="menu" aria-label={t("account")} onKeyDown={moveFocus}>
            {actions.map((a) => <ActionRow key={a.id} action={a} close={close} />)}
          </div>
          {switches}
          {extra && <div style={{ padding: `${SPACE.sm} ${SPACE.md}`, borderTop: `1px solid ${K.line}`, fontSize: TYPE.caption }}>{extra}</div>}
        </div>
      )}
    </div>
  );
}

/** The avatar and the name; grey bars while the name loads. The initials are CSS content: as text they would stand
 *  before the name in the button's visible words, which its accessible name must match (WCAG 2.5.3). */
function Identity({ account: { name, initials } }: { account: ShellAccount }) {
  if (!name) {
    return (
      <>
        <SkeletonStyle />
        <SkeletonBar w={28} h={28} r={14} />
        <span data-kit-top="account-name"><SkeletonBar w={84} h={12} /></span>
      </>
    );
  }
  return (
    <>
      <span aria-hidden="true" data-kit-top="avatar" data-initials={initials} style={AVATAR_STYLE} />
      <span data-kit-top="account-name" style={{ ...ONE_LINE, fontSize: TYPE.small, fontWeight: 500, color: K.ink, maxWidth: 120 }}>{name}</span>
    </>
  );
}

function ActionRow({ action, close }: { action: ShellAction; close: () => void }) {
  const newTab = useT(RECORD_MESSAGES)("newTab");
  const { label, icon, testId, href, open, onSelect } = action;
  const body = <><span style={{ color: K.muted2, display: "flex" }}>{icon}</span>{label}</>;
  if (href === undefined) {
    return (
      <ListButton role="menuitem" testId={testId} onClick={() => { close(); onSelect(); }} style={ROW_STYLE}>{body}</ListButton>
    );
  }
  return (
    <ItemLink
      open={open}
      href={href}
      role="menuitem"
      aria-label={open === "tab" ? `${label} ${newTab}` : undefined}
      data-testid={testId}
      onClick={close}
      className={`${BUTTON_CLASS} aa-kit-listbtn`}
      style={ROW_STYLE}
    >
      {body}
      {open === "tab" && <ArrowUpRight size={12} aria-hidden="true" />}
    </ItemLink>
  );
}

const ONE_LINE: CSSProperties = { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" };
const AVATAR_STYLE: CSSProperties = {
  width: 28, height: 28, borderRadius: "50%", background: K.accent, display: "grid", placeItems: "center",
  color: "var(--aa-on-accent)", fontWeight: 700, fontSize: TYPE.caption,
};
const PANEL_STYLE: CSSProperties = {
  position: "absolute", top: "100%", right: 0, marginTop: SPACE.xs, width: "max-content", minWidth: 200, maxWidth: 280, zIndex: 100,
  background: K.card, border: `1px solid ${K.line}`, borderRadius: 10, boxShadow: K.elev2, overflow: "hidden",
};
const ROW_STYLE: CSSProperties = {
  display: "flex", alignItems: "center", gap: SPACE.sm, width: "100%", boxSizing: "border-box", padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: 0,
  color: K.ink3, fontSize: TYPE.small, fontFamily: sans, textAlign: "left", textDecoration: "none",
};
