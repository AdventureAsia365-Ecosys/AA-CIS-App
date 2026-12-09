// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/Tabs.tsx
// The kit Tabs (moved out of primitives.tsx for Tabs v2, S300 UI audit P2-04; primitives.tsx re-exports Tabs, TabItem,
// tabStripMask and scrollToShow, so no import changes).
//
// variant "track" (default): the grey track with the active tab raised, as since AA-662.
// variant "underline" (AA-994): the tab strip under a detail page header (Booking trip case, customer, supplier): a
// role="tablist" labelled by `ariaLabel`, each tab role="tab" with aria-selected, a 2px accent underline on the
// active one, an optional count after the label, disabled tabs with a `title` reason. Tab enters on the active tab;
// the arrow keys (and Home / End) move and select, skipping disabled tabs.
// variant "links" (v2): the same underline look for sections that are pages of their own (each tab has `href`): a
// <nav aria-label> of real links, the current one with aria-current="page". No tab roles (a link list is not a tab
// list): Tab moves through the links, a click navigates (through the app's KitLinkProvider, e.g. next/link).
//
// v2 additions, all opt-in (a strip without them renders the same DOM as before):
//   - `urlParam="tab"`: the open tab lives in the URL (?tab=<key>). On mount the strip reads it and calls onChange with
//     the key it names (an unknown key is ignored); each later change replaces the URL (history.replaceState, no new
//     history entry, other params kept). Until the first change the URL is left as it came (a page that opened on its
//     default tab keeps a clean address); after a change it always names the tab, so a reload opens that one even
//     when the page computed its start tab from another param.
//   - `overflowAfter={n}`: tabs after the n-th go behind a "More" button (a disclosure list after the strip; it reads
//     "More: <label>" and looks selected while the active tab is one of them). Escape, a pick, a click outside, a
//     resize, a scroll that moves the button, or the focus leaving the button and the list (Tab out) closes it.

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { K, TYPE, RADIUS, sans, SPACE } from "./tokens";
import { ButtonStyles, BUTTON_CLASS, rovingTarget } from "./Buttons";
import { KitLink, type KitLinkComponent } from "./KitLink";
import { NAV_PATTERN_MESSAGES } from "./navPatterns.messages";
import { searchWithTab, splitOverflow, tabFromSearch } from "./tabsUrl";
import { useT } from "./useI18n";

// Room the underline strip keeps for the label focus ring (2px ring at a 2px offset).
const TAB_RING_ROOM = 4;

// S262 (AA-804 live finding F7) — a tab strip wider than its box scrolls sideways; on a phone nothing showed that, and
// the active tab could sit out of view (Budgets, the fifth tab). The strip now fades the edge that has more tabs
// behind it (a mask, so it works on any background) and scrolls the active tab into view when it changes. Pure DOM
// reads, no layout change: the markup and the test ids are the same as before.
const TAB_FADE_PX = 28;

/** The mask of a strip with more tabs to the left and / or right ("none" when everything fits). */
export function tabStripMask(left: boolean, right: boolean): string {
  if (!left && !right) return "none";
  const l = left ? `transparent 0, #000 ${TAB_FADE_PX}px` : "#000 0";
  const r = right ? `#000 calc(100% - ${TAB_FADE_PX}px), transparent 100%` : "#000 100%";
  return `linear-gradient(to right, ${l}, ${r})`;
}

/** The scrollLeft that brings [start, start + width) into a box of `clientWidth` scrolled to `scrollLeft` (with a
 *  margin so the fade does not cover it), or null when it is already in view. Pure. */
export function scrollToShow(scrollLeft: number, clientWidth: number, start: number, width: number,
  margin = TAB_FADE_PX): number | null {
  if (start - margin < scrollLeft) return Math.max(0, start - margin);
  if (start + width + margin > scrollLeft + clientWidth) return start + width + margin - clientWidth;
  return null;
}

function useTabStrip(activeKey: string) {
  const [el, setEl] = useState<HTMLElement | null>(null);
  const [edges, setEdges] = useState({ left: false, right: false });
  useEffect(() => {
    if (!el) return;
    const measure = () => {
      const left = el.scrollLeft > 1;
      const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 1;
      setEdges((e) => (e.left === left && e.right === right ? e : { left, right }));
    };
    const ro = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    ro?.observe(el);
    el.addEventListener("scroll", measure, { passive: true });
    const frame = typeof requestAnimationFrame === "undefined" ? null : requestAnimationFrame(measure);
    return () => {
      ro?.disconnect();
      el.removeEventListener("scroll", measure);
      if (frame !== null) cancelAnimationFrame(frame);
    };
  }, [el]);
  useEffect(() => {
    if (!el) return;
    const btn = el.querySelector<HTMLElement>('[data-kit-tab-active="true"]');
    if (!btn) return;
    const next = scrollToShow(el.scrollLeft, el.clientWidth, btn.offsetLeft - el.offsetLeft, btn.offsetWidth);
    if (next !== null) scrollStripTo(el, next);
  }, [el, activeKey]);
  const mask = tabStripMask(edges.left, edges.right);
  const fade: React.CSSProperties = mask === "none" ? {} : { maskImage: mask, WebkitMaskImage: mask };
  return [setEl, fade] as const;
}

/** Scroll a tab strip to `left`. jsdom (the consumers' component tests) has no Element.scrollTo: set scrollLeft there
 * instead of throwing. A module function, so the hook does not mutate its own state value. */
function scrollStripTo(el: HTMLElement, left: number): void {
  if (typeof el.scrollTo === "function") el.scrollTo({ left });
  else el.scrollLeft = left;
}

/** Replace the current URL's query with `search` (no new history entry; path, hash and history state kept). */
function replaceSearch(search: string): void {
  const { pathname, hash } = window.location;
  window.history.replaceState(window.history.state, "", `${pathname}${search}${hash}`);
}

/** `urlParam`: read the tab from the URL once on mount, then keep the URL on the active tab. */
function useTabUrl(param: string | undefined, active: string, keys: readonly string[], onChange?: (k: string) => void) {
  const latest = useRef({ keys, onChange });
  useEffect(() => {
    latest.current = { keys, onChange };
  });
  const start = useRef(active);
  const seen = useRef<string | null>(null);
  useEffect(() => {
    if (!param) return;
    const want = tabFromSearch(window.location.search, param, latest.current.keys);
    if (want !== null && want !== start.current) latest.current.onChange?.(want);
  }, [param]);
  useEffect(() => {
    if (!param) return;
    // The first run is the mount: the read above owns it. After that, each real change of the active tab is written.
    if (seen.current === null || seen.current === active) {
      seen.current = active;
      return;
    }
    seen.current = active;
    const next = searchWithTab(window.location.search, param, active);
    if (next !== window.location.search) replaceSearch(next);
  }, [param, active]);
}

export type TabItem = {
  key: string;
  label: React.ReactNode;
  /** underline / links: a small count after the label ("Proposals 3"). */
  count?: React.ReactNode;
  /** Shown but not selectable (give the reason as `title`). */
  disabled?: boolean;
  title?: string;
  /** links: the page this tab opens. */
  href?: string;
};

// Link tabs and the "More" list: hover and focus rules (inline styles cannot hold :hover / :focus-visible).
const NAV_CSS =
  `.aa-kit-tablink{outline:none}` +
  `.aa-kit-tablink:not([aria-current]):hover{color:${K.ink} !important}` +
  `.aa-kit-tablink:focus-visible>.aa-kit-tab__label{outline:2px solid var(--aa-focus-ring);outline-offset:2px;` +
  `box-shadow:0 0 0 2px var(--aa-focus-halo);border-radius:4px}` +
  `.aa-kit-tabmore-item{outline:none}` +
  `.aa-kit-tabmore-item:hover,.aa-kit-tabmore-item:focus-visible{background:${K.accentTint}}` +
  `.aa-kit-tabmore-item:focus-visible{outline:2px solid var(--aa-focus-ring);outline-offset:-2px}`;

function NavStyles() {
  return <style href="aa-kit-tabs" precedence="default">{NAV_CSS}</style>;
}

const MORE_PANEL_WIDTH = 220;

/** The "More" button's words: the active tab's label when it is behind the button (plain text labels only). */
function moreLabelOf(items: TabItem[], active: string): string | null {
  const label = items.find((it) => it.key === active)?.label;
  return typeof label === "string" || typeof label === "number" ? String(label) : null;
}

/** The "More" button looks like a tab of its strip (selected while the active tab is behind it). */
function moreButtonLook(underline: boolean, on: boolean): { className: string; style: React.CSSProperties } {
  if (underline) return { className: `${BUTTON_CLASS} aa-kit-tab`, style: underlineTabStyle(on) };
  return { className: BUTTON_CLASS, style: { ...trackTabStyle(on), display: "inline-flex", alignItems: "center" } };
}

function moreItemStyle(sel: boolean, disabled?: boolean): React.CSSProperties {
  return {
    display: "flex", width: "100%", alignItems: "center", gap: SPACE.sm, padding: `${SPACE.sm} ${SPACE.md}`, textAlign: "left",
    fontSize: TYPE.small, fontFamily: sans, border: "none", background: "transparent", textDecoration: "none",
    boxSizing: "border-box", fontWeight: sel ? 600 : 400, color: sel ? K.ink : K.body,
    cursor: disabled ? "not-allowed" : "pointer", opacity: disabled ? 0.5 : 1,
  };
}

/** One entry of the "More" list: a link (links variant) or a button that picks the tab. */
function MoreItem({ it, sel, onPick, linkAs }: { it: TabItem; sel: boolean; onPick: (k: string) => void; linkAs?: KitLinkComponent }) {
  const count = it.count != null && <span style={{ marginLeft: "auto", fontSize: TYPE.caption, color: K.muted2 }}>{it.count}</span>;
  if (it.href !== undefined) {
    return (
      <KitLink linkAs={linkAs} href={it.href} className="aa-kit-tabmore-item" style={moreItemStyle(sel)}
        aria-current={sel ? "page" : undefined} data-kit-tabmore-item="">
        {it.label}
        {count}
      </KitLink>
    );
  }
  return (
    <button type="button" className="aa-kit-tabmore-item" data-kit-tabmore-item="" aria-current={sel ? "true" : undefined}
      disabled={it.disabled} title={it.title} onClick={() => onPick(it.key)} style={moreItemStyle(sel, it.disabled)}>
      {it.label}
      {count}
    </button>
  );
}

/** The "More" list's keys, on the box that holds the button and the list (never on window, so a key pressed
 *  anywhere else on the page is left alone): Escape closes and gives the focus back to the button; ArrowDown /
 *  ArrowUp move through the enabled entries (from the button too). */
function moreKeyDown(e: React.KeyboardEvent, panel: HTMLUListElement | null, close: () => void): void {
  if (e.key === "Escape") {
    e.preventDefault();
    close();
    return;
  }
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const all = Array.from(panel?.querySelectorAll<HTMLElement>("[data-kit-tabmore-item]:not([disabled])") ?? []);
  if (all.length === 0) return;
  e.preventDefault();
  const at = all.indexOf(document.activeElement as HTMLElement);
  const next = e.key === "ArrowDown" ? (at + 1) % all.length : (at - 1 + all.length) % all.length;
  all[next].focus({ preventScroll: true });
}

/** While the list is open: a mousedown outside the button and the list, a resize, or a scroll that moves the button
 *  (the list is position: fixed and would come loose from it) closes it; the first enabled entry takes the focus. A
 *  scroll event that does not move the button (one queued by the scroll that brought the button into view just before
 *  the click: scroll events arrive a frame late) leaves the list open. */
function useMoreDismiss(open: boolean, box: React.RefObject<HTMLDivElement | null>,
  btn: React.RefObject<HTMLButtonElement | null>, dismiss: () => void) {
  useEffect(() => {
    if (!open) return;
    const at = btn.current?.getBoundingClientRect();
    const onDown = (e: MouseEvent) => {
      if (!(e.target instanceof Node && box.current?.contains(e.target))) dismiss();
    };
    const onScroll = () => {
      const now = btn.current?.getBoundingClientRect();
      if (!at || !now || Math.abs(now.top - at.top) > 1 || Math.abs(now.left - at.left) > 1) dismiss();
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("resize", dismiss);
    window.addEventListener("scroll", onScroll, { capture: true, passive: true });
    box.current?.querySelector<HTMLElement>("[data-kit-tabmore-item]:not([disabled])")?.focus({ preventScroll: true });
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("resize", dismiss);
      window.removeEventListener("scroll", onScroll, { capture: true });
    };
  }, [open, box, btn, dismiss]);
}

/** The "More" disclosure: a button after the strip and, open, a list of the overflow tabs (buttons, or links).
 *  The list closes when the focus leaves the button and the list (Tab out of it), so the page's own keys are never
 *  caught by a list nobody is in. */
function TabsMore({
  items,
  active,
  onPick,
  underline,
  linkAs,
}: {
  items: TabItem[];
  active: string;
  onPick: (k: string) => void;
  underline: boolean;
  linkAs?: KitLinkComponent;
}) {
  const t = useT(NAV_PATTERN_MESSAGES);
  const listId = useId();
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLUListElement>(null);
  const open = pos !== null;
  const on = items.some((it) => it.key === active);
  const currentLabel = moreLabelOf(items, active);
  const dismiss = useCallback(() => setPos(null), []);
  useMoreDismiss(open, box, btn, dismiss);

  /** Close and give the focus back to the button (it moves before the list unmounts, so it is never lost). */
  function close() {
    btn.current?.focus();
    setPos(null);
  }

  function toggle() {
    if (open) return close();
    const r = btn.current?.getBoundingClientRect();
    if (!r) return;
    const left = Math.max(8, Math.min(r.left, window.innerWidth - MORE_PANEL_WIDTH - 8));
    setPos({ top: r.bottom + 4, left });
  }

  const look = moreButtonLook(underline, on);
  return (
    <div
      ref={box}
      data-kit-tabs-more=""
      onKeyDown={open ? (e) => moreKeyDown(e, panel.current, close) : undefined}
      onBlur={open ? (e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) dismiss();
      } : undefined}
      style={{ flexShrink: 0, display: "flex", alignItems: underline ? "flex-start" : "center" }}
    >
      <ButtonStyles />
      <NavStyles />
      <button
        ref={btn}
        type="button"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        data-kit-tab-active={on ? "true" : undefined}
        // Open: a mousedown on the button keeps the focus in the list (see the list's onMouseDown), the click closes.
        onMouseDown={open ? (e) => e.preventDefault() : undefined}
        onClick={toggle}
        className={look.className}
        style={look.style}
      >
        <span className="aa-kit-tab__label" style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs }}>
          {currentLabel ? t("tabsMoreWith", currentLabel) : t("tabsMore")}
          <ChevronDown size={14} aria-hidden />
        </span>
      </button>
      {open && (
        <ul
          ref={panel}
          id={listId}
          aria-label={t("tabsMoreList")}
          // A mousedown in the list keeps the focus where it is (Safari does not focus a clicked button, so the
          // focus would otherwise leave the box and close the list before the click lands).
          onMouseDown={(e) => e.preventDefault()}
          onClick={close}
          style={{
            position: "fixed", zIndex: 9000, top: pos.top, left: pos.left, width: MORE_PANEL_WIDTH, margin: 0,
            listStyle: "none", padding: `${SPACE.xs} 0`, borderRadius: RADIUS.lg, border: `1px solid ${K.line}`,
            background: K.surfaceRaised, boxShadow: K.elev2,
          }}
        >
          {items.map((it) => (
            <li key={it.key}><MoreItem it={it} sel={it.key === active} onPick={onPick} linkAs={linkAs} /></li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** The underline look shared by the underline tabs and the link tabs. */
function underlineTabStyle(on: boolean, disabled?: boolean): React.CSSProperties {
  return {
    margin: 0,
    padding: "0 0 10px",
    border: "none",
    borderBottom: `2px solid ${on ? K.accent : "transparent"}`,
    borderRadius: 0,
    background: "transparent",
    color: on ? K.accentDeep : K.muted,
    fontSize: TYPE.small,
    fontWeight: on ? 600 : 400,
    fontFamily: sans,
    whiteSpace: "nowrap",
    flexShrink: 0,
    cursor: disabled ? "not-allowed" : "pointer",
    transition: "color .15s, border-color .15s",
  };
}

/** The track look (the grey track's raised active tab), shared by the track tabs and their "More" button. */
function trackTabStyle(on: boolean, disabled?: boolean): React.CSSProperties {
  return {
    padding: "7px 16px",
    borderRadius: 7,
    border: "none",
    background: on ? K.card : "transparent",
    color: on ? K.ink : K.muted,
    fontSize: TYPE.small,
    fontWeight: on ? 600 : 400,
    cursor: disabled ? "not-allowed" : "pointer",
    fontFamily: sans,
    boxShadow: on ? K.elev1 : "none",
    transition: "all .15s",
    whiteSpace: "nowrap",
    flexShrink: 0,
  };
}

function TabLabel({ t }: { t: TabItem }) {
  return (
    <span className="aa-kit-tab__label">
      {t.label}
      {t.count != null && <span style={{ marginLeft: SPACE.xs, fontSize: TYPE.caption, color: K.muted2 }}>{t.count}</span>}
    </span>
  );
}

export type TabsProps = {
  tabs: TabItem[];
  active: string;
  /** track / underline: called with the picked key (required there); links: optional (the link navigates). */
  onChange?: (k: string) => void;
  variant?: "track" | "underline" | "links";
  /** The tab list's (or the link nav's) name for screen readers ("Trip case sections"). */
  ariaLabel?: string;
  /** underline / links: space between tabs in px (default 24). */
  gap?: number;
  testId?: string;
  /** underline / links: merged into the strip (a negative bottom margin to sit on a header border). The top, left and
   * right margins and paddings are the kit's (room for the focus ring): override them only on purpose. */
  style?: React.CSSProperties;
  /** underline / links: layout utilities for Tailwind apps (a bottom margin such as `-mb-px` is fine; inline top /
   * left / right margins win over a class). */
  className?: string;
  /** track / underline: keep the open tab in this URL query param (?tab=<key>), so reload and links keep it. */
  urlParam?: string;
  /** Show this many tabs; the rest go behind "More" (no limit by default). */
  overflowAfter?: number;
  /** links: this strip's link component (default: the app's KitLinkProvider, else a plain <a>). */
  linkAs?: KitLinkComponent;
};

/** What every strip look renders from: the visible tabs, the tab stop, the handlers, the strip ref and its fade. */
type StripModel = {
  visible: TabItem[];
  active: string;
  current: number;
  tabStop: number;
  pick: (k: string) => void;
  onKey: (e: React.KeyboardEvent<HTMLButtonElement>, from: number) => void;
  stripFade: React.CSSProperties;
  ariaLabel?: string;
  /** The "More" disclosure, or null when every tab is visible. */
  more: React.ReactNode;
};

/** The first enabled tab when the active one is hidden, disabled or unknown (one tab stop in the tablist). */
function tabStopOf(visible: TabItem[], current: number): number {
  return current >= 0 && !visible[current].disabled ? current : visible.findIndex((t) => !t.disabled);
}

/** The strip's ref callback (kept out of the model: a value used as `ref` is a ref to the React compiler lint). */
type StripRef = (el: HTMLElement | null) => void;

function useStripModel(p: TabsProps): [StripModel, StripRef] {
  const { tabs, active, onChange, overflowAfter, linkAs, ariaLabel } = p;
  const [attachStrip, stripFade] = useTabStrip(active);
  const { visible, more } = splitOverflow(tabs, overflowAfter);
  const pick = (k: string) => {
    if (k !== active) onChange?.(k);
  };
  const current = visible.findIndex((t) => t.key === active);
  // Both tab variants are an ARIA tab list (AA-1008 S6f: the track variant too, so a test or a screen reader finds a
  // tab by role "tab", never "button"): one tab stop (the active tab), arrow keys move and select (automatic
  // activation); ArrowUp / ArrowDown are left to the page (a horizontal list).
  const onKey = (e: React.KeyboardEvent<HTMLButtonElement>, from: number) => {
    if (e.key === "ArrowUp" || e.key === "ArrowDown") return;
    const i = rovingTarget(visible, from, e.key);
    if (i === null) return;
    e.preventDefault();
    if (i < 0) return;
    // The strip's own tabs, in order (no refs: the tab list is the button's parent).
    e.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>(':scope > [role="tab"]')[i]?.focus();
    pick(visible[i].key);
  };
  const moreMenu = more.length > 0
    ? <TabsMore items={more} active={active} onPick={pick} underline={p.variant === "underline" || p.variant === "links"} linkAs={linkAs} />
    : null;
  const model = { visible, active, current, tabStop: tabStopOf(visible, current), pick, onKey, stripFade, ariaLabel, more: moreMenu };
  return [model, attachStrip];
}

/** The focus ring is drawn around each tab's label (Buttons.tsx, .aa-kit-tab__label) and reaches 4px past it; the
 *  strip scrolls sideways (overflow clips), so it keeps 4px of room on the top / left / right, taken back with
 *  negative margins so the tabs stay where they were. The bottom is left alone (the label ring fits in the tab's 10px
 *  bottom padding), so a bottom margin or baseline from `className` keeps working. */
function underlineStrip(gap: number, fade: React.CSSProperties): React.CSSProperties {
  return {
    display: "flex",
    gap,
    maxWidth: `calc(100% + ${2 * TAB_RING_ROOM}px)`,
    overflowX: "auto",
    paddingTop: TAB_RING_ROOM,
    paddingLeft: TAB_RING_ROOM,
    paddingRight: TAB_RING_ROOM,
    marginTop: -TAB_RING_ROOM,
    marginLeft: -TAB_RING_ROOM,
    marginRight: -TAB_RING_ROOM,
    fontFamily: sans,
    ...fade,
  };
}

/** Where the outer hooks go: on the strip itself, or (with "More") on the box that holds the strip and the button. */
type Outer = { testId?: string; className?: string; style?: React.CSSProperties };

function outerOf(m: StripModel, o: Outer): { strip: Outer; box: Outer } {
  return m.more ? { strip: {}, box: o } : { strip: o, box: {} };
}

/** underline / links with "More": the strip and the button side by side. */
function WithMore({ m, box, gap, children }: { m: StripModel; box: Outer; gap: number; children: React.ReactNode }) {
  if (!m.more) return <>{children}</>;
  return (
    <div data-testid={box.testId} className={box.className} style={{ display: "flex", gap, alignItems: "flex-start", minWidth: 0, ...box.style }}>
      <div style={{ minWidth: 0, flex: "0 1 auto" }}>{children}</div>
      {m.more}
    </div>
  );
}

function LinkStrip({ m, stripRef, linkAs, gap, outer }: {
  m: StripModel; stripRef: StripRef; linkAs?: KitLinkComponent; gap: number; outer: Outer;
}) {
  const { strip, box } = outerOf(m, outer);
  return (
    <WithMore m={m} box={box} gap={gap}>
      <nav ref={stripRef} aria-label={m.ariaLabel} data-testid={strip.testId} className={strip.className}
        style={{ ...underlineStrip(gap, m.stripFade), ...strip.style }}>
        <NavStyles />
        {m.visible.map((t) => {
          const on = t.key === m.active;
          return (
            <KitLink key={t.key} linkAs={linkAs} href={t.href ?? "#"} title={t.title} className="aa-kit-tablink"
              aria-current={on ? "page" : undefined} data-kit-tab-active={on ? "true" : undefined}
              style={{ ...underlineTabStyle(on), textDecoration: "none", display: "inline-block" }}>
              <TabLabel t={t} />
            </KitLink>
          );
        })}
      </nav>
    </WithMore>
  );
}

/** One tab of a tablist (track or underline look). */
function TabButton({ m, t, i, underline }: { m: StripModel; t: TabItem; i: number; underline: boolean }) {
  const on = i === m.current;
  return (
    <button
      type="button"
      role="tab"
      aria-selected={on}
      data-kit-tab-active={on ? "true" : undefined}
      disabled={t.disabled}
      title={t.title}
      tabIndex={i === m.tabStop ? 0 : -1}
      onClick={() => m.pick(t.key)}
      onKeyDown={(e) => m.onKey(e, i)}
      className={underline ? `${BUTTON_CLASS} aa-kit-tab` : undefined}
      style={underline ? underlineTabStyle(on, t.disabled) : trackTabStyle(on, t.disabled)}
    >
      {underline ? <TabLabel t={t} /> : t.label}
    </button>
  );
}

function UnderlineStrip({ m, stripRef, gap, outer }: { m: StripModel; stripRef: StripRef; gap: number; outer: Outer }) {
  const { strip, box } = outerOf(m, outer);
  return (
    <>
      <ButtonStyles />
      <WithMore m={m} box={box} gap={gap}>
        <div ref={stripRef} role="tablist" aria-label={m.ariaLabel} data-testid={strip.testId} className={strip.className}
          style={{ ...underlineStrip(gap, m.stripFade), ...strip.style }}>
          {m.visible.map((t, i) => <TabButton key={t.key} m={m} t={t} i={i} underline />)}
        </div>
      </WithMore>
    </>
  );
}

function TrackStrip({ m, stripRef, testId }: { m: StripModel; stripRef: StripRef; testId?: string }) {
  const track = (
    <div
      ref={stripRef}
      role="tablist"
      aria-label={m.ariaLabel}
      data-testid={m.more ? undefined : testId}
      style={{
        display: "flex",
        gap: SPACE.xs,
        padding: m.more ? 0 : SPACE.xs,
        background: m.more ? "transparent" : K.line2,
        borderRadius: RADIUS.md,
        width: "fit-content",
        // S252 — more tabs than fit on a phone scroll inside the bar (like adminUi.TabBar since S224); the page never
        // scrolls sideways. S262: the edge with more tabs fades, and the active tab is scrolled into view.
        maxWidth: "100%",
        overflowX: "auto",
        fontFamily: sans,
        ...m.stripFade,
      }}
    >
      {m.visible.map((t, i) => <TabButton key={t.key} m={m} t={t} i={i} underline={false} />)}
    </div>
  );
  if (!m.more) return track;
  // With "More", the grey track holds the strip and the button together (the button is not a tab: it sits beside the
  // tablist, so the tablist keeps only tab children).
  return (
    <div data-testid={testId} style={{
      display: "flex", gap: SPACE.xs, padding: SPACE.xs, background: K.line2, borderRadius: RADIUS.md,
      width: "fit-content", maxWidth: "100%", alignItems: "center", fontFamily: sans,
    }}>
      <div style={{ minWidth: 0, flex: "0 1 auto", display: "flex" }}>{track}</div>
      {m.more}
    </div>
  );
}

export function Tabs(props: TabsProps) {
  const { tabs, active, onChange, variant, urlParam, testId, className, style, linkAs } = props;
  const gap = props.gap ?? 24;
  useTabUrl(variant === "links" ? undefined : urlParam, active, tabs.filter((t) => !t.disabled).map((t) => t.key), onChange);
  const [m, stripRef] = useStripModel(props);
  if (variant === "links") return <LinkStrip m={m} stripRef={stripRef} linkAs={linkAs} gap={gap} outer={{ testId, className, style }} />;
  if (variant === "underline") return <UnderlineStrip m={m} stripRef={stripRef} gap={gap} outer={{ testId, className, style }} />;
  return <TrackStrip m={m} stripRef={stripRef} testId={testId} />;
}
