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
//     "More: <label>" and looks selected while the active tab is one of them). Escape or a pick closes it.

import { useEffect, useId, useRef, useState } from "react";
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

/** The "More" disclosure: a button after the strip and, open, a list of the overflow tabs (buttons, or links). */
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
  const btn = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLUListElement>(null);
  const open = pos !== null;
  const current = items.find((it) => it.key === active);
  const currentLabel = current && (typeof current.label === "string" || typeof current.label === "number")
    ? String(current.label) : null;

  useEffect(() => {
    if (!open) return;
    const close = () => setPos(null);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        close();
        btn.current?.focus();
        return;
      }
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      const all = Array.from(panel.current?.querySelectorAll<HTMLElement>("[data-kit-tabmore-item]:not([disabled])") ?? []);
      if (all.length === 0) return;
      e.preventDefault();
      const at = all.indexOf(document.activeElement as HTMLElement);
      const next = e.key === "ArrowDown" ? (at + 1) % all.length : (at - 1 + all.length) % all.length;
      all[next].focus();
    };
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (!panel.current?.contains(target) && !btn.current?.contains(target)) close();
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("mousedown", onDown);
    window.addEventListener("resize", close);
    panel.current?.querySelector<HTMLElement>("[data-kit-tabmore-item]:not([disabled])")?.focus();
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  function toggle() {
    if (open) return setPos(null);
    const r = btn.current?.getBoundingClientRect();
    if (!r) return;
    const left = Math.max(8, Math.min(r.left, window.innerWidth - MORE_PANEL_WIDTH - 8));
    setPos({ top: r.bottom + 4, left });
  }

  const on = !!current;
  const itemStyle: React.CSSProperties = {
    display: "flex", width: "100%", alignItems: "center", gap: SPACE.sm, padding: `${SPACE.sm} ${SPACE.md}`, textAlign: "left",
    fontSize: TYPE.small, fontFamily: sans, border: "none", background: "transparent", color: K.body,
    textDecoration: "none", cursor: "pointer", boxSizing: "border-box",
  };
  return (
    <div data-kit-tabs-more="" style={{ flexShrink: 0, display: "flex", alignItems: underline ? "flex-start" : "center" }}>
      <ButtonStyles />
      <NavStyles />
      <button
        ref={btn}
        type="button"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        data-kit-tab-active={on ? "true" : undefined}
        onClick={toggle}
        className={underline ? `${BUTTON_CLASS} aa-kit-tab` : BUTTON_CLASS}
        style={underline ? underlineTabStyle(on) : { ...trackTabStyle(on), display: "inline-flex", alignItems: "center" }}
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
          onClick={() => {
            setPos(null);
            btn.current?.focus();
          }}
          style={{
            position: "fixed", zIndex: 9000, top: pos.top, left: pos.left, width: MORE_PANEL_WIDTH, margin: 0,
            listStyle: "none", padding: `${SPACE.xs} 0`, borderRadius: RADIUS.lg, border: `1px solid ${K.line}`,
            background: K.surfaceRaised, boxShadow: K.elev2,
          }}
        >
          {items.map((it) => {
            const sel = it.key === active;
            const style = { ...itemStyle, fontWeight: sel ? 600 : 400, color: sel ? K.ink : K.body };
            return (
              <li key={it.key}>
                {it.href !== undefined ? (
                  <KitLink linkAs={linkAs} href={it.href} className="aa-kit-tabmore-item" style={style}
                    aria-current={sel ? "page" : undefined} data-kit-tabmore-item="">
                    {it.label}
                    {it.count != null && <span style={{ marginLeft: "auto", fontSize: TYPE.caption, color: K.muted2 }}>{it.count}</span>}
                  </KitLink>
                ) : (
                  <button type="button" className="aa-kit-tabmore-item" data-kit-tabmore-item="" aria-current={sel ? "true" : undefined}
                    disabled={it.disabled} title={it.title} onClick={() => onPick(it.key)}
                    style={{ ...style, cursor: it.disabled ? "not-allowed" : "pointer", opacity: it.disabled ? 0.5 : 1 }}>
                    {it.label}
                    {it.count != null && <span style={{ marginLeft: "auto", fontSize: TYPE.caption, color: K.muted2 }}>{it.count}</span>}
                  </button>
                )}
              </li>
            );
          })}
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

export function Tabs({
  tabs,
  active,
  onChange,
  variant = "track",
  ariaLabel,
  gap = 24,
  testId,
  style,
  className,
  urlParam,
  overflowAfter,
  linkAs,
}: {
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
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const [attachStrip, stripFade] = useTabStrip(active);
  const links = variant === "links";
  useTabUrl(links ? undefined : urlParam, active, tabs.filter((t) => !t.disabled).map((t) => t.key), onChange);
  const { visible, more } = splitOverflow(tabs, overflowAfter);
  const pick = (k: string) => {
    if (k !== active) onChange?.(k);
  };
  const moreMenu = more.length > 0
    ? <TabsMore items={more} active={active} onPick={pick} underline={variant !== "track"} linkAs={linkAs} />
    : null;
  // Both tab variants are an ARIA tab list (AA-1008 S6f: the track variant too, so a test or a screen reader finds a
  // tab by role "tab", never "button"): one tab stop (the active tab), arrow keys move and select (automatic
  // activation); ArrowUp / ArrowDown are left to the page (a horizontal list).
  const current = visible.findIndex((t) => t.key === active);
  const tabStop = current >= 0 && !visible[current].disabled ? current : visible.findIndex((t) => !t.disabled);
  const onKey = (e: React.KeyboardEvent<HTMLButtonElement>, from: number) => {
    if (e.key === "ArrowUp" || e.key === "ArrowDown") return;
    const i = rovingTarget(visible, from, e.key);
    if (i === null) return;
    e.preventDefault();
    if (i < 0) return;
    refs.current[i]?.focus();
    pick(visible[i].key);
  };
  // The focus ring is drawn around each tab's label (Buttons.tsx, .aa-kit-tab__label) and reaches 4px past it; the
  // strip scrolls sideways (overflow clips), so it keeps 4px of room on the top / left / right, taken back with
  // negative margins so the tabs stay where they were. The bottom is left alone (the label ring fits in the tab's
  // 10px bottom padding), so a bottom margin or baseline from `className` keeps working.
  const underlineStrip: React.CSSProperties = {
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
    ...stripFade,
  };
  if (links) {
    const nav = (
      <nav ref={attachStrip} aria-label={ariaLabel} data-testid={more.length ? undefined : testId}
        className={more.length ? undefined : className} style={more.length ? underlineStrip : { ...underlineStrip, ...style }}>
        <NavStyles />
        {visible.map((t) => {
          const on = t.key === active;
          return (
            <KitLink key={t.key} linkAs={linkAs} href={t.href ?? "#"} title={t.title} className="aa-kit-tablink"
              aria-current={on ? "page" : undefined} data-kit-tab-active={on ? "true" : undefined}
              style={{ ...underlineTabStyle(on), textDecoration: "none", display: "inline-block" }}>
              <TabLabel t={t} />
            </KitLink>
          );
        })}
      </nav>
    );
    if (!moreMenu) return nav;
    return (
      <div data-testid={testId} className={className} style={{ display: "flex", gap, alignItems: "flex-start", minWidth: 0, ...style }}>
        <div style={{ minWidth: 0, flex: "0 1 auto" }}>{nav}</div>
        {moreMenu}
      </div>
    );
  }
  if (variant === "underline") {
    const list = (
      <div
        ref={attachStrip}
        role="tablist"
        aria-label={ariaLabel}
        data-testid={moreMenu ? undefined : testId}
        className={moreMenu ? undefined : className}
        style={moreMenu ? underlineStrip : { ...underlineStrip, ...style }}
      >
        {visible.map((t, i) => {
          const on = i === current;
          return (
            <button
              key={t.key}
              ref={(el) => {
                refs.current[i] = el;
              }}
              type="button"
              role="tab"
              aria-selected={on}
              data-kit-tab-active={on ? "true" : undefined}
              disabled={t.disabled}
              title={t.title}
              tabIndex={i === tabStop ? 0 : -1}
              onClick={() => pick(t.key)}
              onKeyDown={(e) => onKey(e, i)}
              className={`${BUTTON_CLASS} aa-kit-tab`}
              style={underlineTabStyle(on, t.disabled)}
            >
              <TabLabel t={t} />
            </button>
          );
        })}
      </div>
    );
    return (
      <>
        <ButtonStyles />
        {moreMenu ? (
          <div data-testid={testId} className={className} style={{ display: "flex", gap, alignItems: "flex-start", minWidth: 0, ...style }}>
            <div style={{ minWidth: 0, flex: "0 1 auto" }}>{list}</div>
            {moreMenu}
          </div>
        ) : list}
      </>
    );
  }
  const track = (
    <div
      ref={attachStrip}
      role="tablist"
      aria-label={ariaLabel}
      data-testid={moreMenu ? undefined : testId}
      style={{
        display: "flex",
        gap: SPACE.xs,
        padding: moreMenu ? 0 : SPACE.xs,
        background: moreMenu ? "transparent" : K.line2,
        borderRadius: RADIUS.md,
        width: "fit-content",
        // S252 — more tabs than fit on a phone scroll inside the bar (like adminUi.TabBar since S224); the page never
        // scrolls sideways. S262: the edge with more tabs fades, and the active tab is scrolled into view.
        maxWidth: "100%",
        overflowX: "auto",
        fontFamily: sans,
        ...stripFade,
      }}
    >
      {visible.map((t, i) => {
        const on = active === t.key;
        return (
          <button
            key={t.key}
            ref={(el) => {
              refs.current[i] = el;
            }}
            type="button"
            role="tab"
            aria-selected={on}
            data-kit-tab-active={on ? "true" : undefined}
            disabled={t.disabled}
            title={t.title}
            tabIndex={i === tabStop ? 0 : -1}
            onClick={() => pick(t.key)}
            onKeyDown={(e) => onKey(e, i)}
            style={trackTabStyle(on, t.disabled)}
          >
            {t.label}
          </button>
        );
      })}
    </div>
  );
  if (!moreMenu) return track;
  // With "More", the grey track holds the strip and the button together (the button is not a tab: it sits beside the
  // tablist, so the tablist keeps only tab children).
  return (
    <div data-testid={testId} style={{
      display: "flex", gap: SPACE.xs, padding: SPACE.xs, background: K.line2, borderRadius: RADIUS.md,
      width: "fit-content", maxWidth: "100%", alignItems: "center", fontFamily: sans,
    }}>
      <div style={{ minWidth: 0, flex: "0 1 auto", display: "flex" }}>{track}</div>
      {moreMenu}
    </div>
  );
}
