// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/primitives.tsx
// AA-662 — shared UI-kit primitives (brand-neutral, inline-style, token-driven).
//
// These are the canonical implementations. The admin (adminUi.tsx) and portal (ui.tsx) modules
// keep their own exported names/signatures and delegate to these where it helps, so the ~26
// existing import sites do not change (see adminUi.tsx shim notes). New UI-v2 pages import from
// here directly.

import {
  AlertTriangle,
  ArrowLeftRight,
  ClipboardList,
  Info,
  Loader2,
  RefreshCw,
  X,
} from "lucide-react";
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { K, TYPE, RADIUS, sans, serif, SPACE, space } from "./tokens";
import { ButtonSizeScope } from "./Buttons";
import { KIT_MESSAGES } from "./kit.messages";
import { Badge, type Tone } from "./Badge";
import { PageHeaderStyles } from "./PageHeaderStyles";
import { HeaderBack, HeaderCrumbs, titleHooks, usePageIa, type Crumb, type PageBack } from "./PageHeaderParts";
import { useT } from "./useI18n";

// ── Breadcrumb (AA-831) ───────────────────────────────────────────────────────
// One-line "<root> / <title>" crumb for a shell top bar. The root and separator never shrink; the
// title is the only flex item that does, and it ends in an ellipsis instead of being hard-clipped
// (S239 UI verify: "Connect your Facebook Pag" at 390px). `minWidth: 0` on both the wrapper and the
// title is what lets a flex item shrink below its text width. The full title stays in `title=`.
export function Breadcrumb({
  root,
  title,
  fontSize = TYPE.small,
  testId = "topbar-breadcrumb",
}: {
  root: string;
  title: string;
  fontSize?: number | string;
  testId?: string;
}) {
  return (
    <div
      data-testid={testId}
      style={{
        display: "flex", alignItems: "center", gap: 6, minWidth: 0, flexShrink: 1,
        overflow: "hidden", whiteSpace: "nowrap", fontSize, fontFamily: sans,
      }}
    >
      <span style={{ color: K.muted2, flexShrink: 0 }}>{root}</span>
      <span aria-hidden style={{ color: K.line, flexShrink: 0 }}>/</span>
      <span
        data-testid={`${testId}-title`}
        title={title || undefined}
        style={{
          color: K.body, fontWeight: 500, minWidth: 0,
          overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
        }}
      >
        {title}
      </span>
    </div>
  );
}

// ── Buttons ───────────────────────────────────────────────────────────────────────────────────────────────────
// The kit buttons live in ./Buttons (AA-994); re-exported here so every barrel that does
// `export * from "./core/primitives"` keeps exporting them. Named, not `export *`: Next.js refuses `export *` in a
// "use client" module. A new export of ./Buttons must be added here too (lib/kitButtons.test.mjs checks it).
export {
  Button, LinkButton, IconButton, ChipButton, Switch, SegmentedControl, ButtonGroup, ListButton, Pressable,
  ButtonStyles, BUTTON_CLASS, rovingTarget, ButtonSizeScope,
} from "./Buttons";
export type {
  BaseButtonProps, ButtonProps, ButtonVariant, ButtonSize, LinkButtonProps, LinkButtonTone, IconButtonProps,
  IconButtonVariant, IconButtonSize, ChipButtonProps, SwitchProps, SegmentedOption, ListButtonProps, PressableProps,
} from "./Buttons";

// ── Tone system + Badge ────────────────────────────────────────────────────────────────────────────────────────
// The one tone vocabulary and the status chip live in ./Badge (S308 visual refresh v2); re-exported here so every
// barrel that does `export * from "./core/primitives"` keeps exporting them.
export { Badge, TONE, type Tone, type ToneStyle } from "./Badge";

// ── Eyebrow ─────────────────────────────────────────────────────────────────
// The small uppercase label over a group of fields, a list or a block of figures ("Retry policy", "Last 30 days"):
// 11px, 600, uppercase, 0.14em tracking, muted, 14px above what it labels. AA-994 S6b: the kit twin of the legacy admin
// `SLabel`, so pages stop restyling the same label by hand. For a card's own title use Section `title`; for the page
// title PageHeader. `tone="onDark"` is for a deliberately dark surface (a hero or the sidebar).
export function Eyebrow({
  children,
  as: Tag = "div",
  tone = "muted",
  testId,
  style,
}: {
  children: React.ReactNode;
  /** The element (a <div> by default; "h3" when it heads a group in the outline, "span" inside a line). */
  as?: "div" | "span" | "h3" | "h4" | "p" | "legend";
  tone?: "muted" | "onDark";
  testId?: string;
  /** Spacing (the default bottom margin is 14px; `marginBottom: 0` inside a flex row). */
  style?: React.CSSProperties;
}) {
  return (
    <Tag
      data-testid={testId}
      style={{
        margin: 0,
        marginBottom: 14,
        fontFamily: sans,
        fontSize: TYPE.caption,
        fontWeight: 600,
        textTransform: "uppercase",
        letterSpacing: "0.14em",
        color: tone === "onDark" ? "rgba(255,255,255,0.5)" : K.muted,
        ...style,
      }}
    >
      {children}
    </Tag>
  );
}

// ── StatusBadge ───────────────────────────────────────────────────────────────
// Driven by a job/row status string (AA-662: "driven by job status, see the job runner issue").
// Maps the known job-runner states to a tone + label; unknown values fall back to neutral.
// AA-994: the label is a key of KIT_MESSAGES (kit.messages.ts), shown in the UI language.
type StatusLabelKey = keyof typeof KIT_MESSAGES.en & `st${string}`;
const STATUS_TONE: Record<string, { tone: Tone; label: StatusLabelKey }> = {
  queued: { tone: "neutral", label: "stQueued" },
  running: { tone: "info", label: "stRunning" },
  succeeded: { tone: "success", label: "stSucceeded" },
  completed: { tone: "success", label: "stCompleted" },
  done: { tone: "success", label: "stDone" },
  failed: { tone: "danger", label: "stFailed" },
  stopped_budget: { tone: "warning", label: "stStoppedBudget" },
  cancelled: { tone: "neutral", label: "stCancelled" },
  canceled: { tone: "neutral", label: "stCancelled" },
  retrying: { tone: "warning", label: "stRetrying" },
  pending: { tone: "warning", label: "stPending" },
  held: { tone: "warning", label: "stHeld" },
  stalled: { tone: "warning", label: "stStalled" },
  ingested: { tone: "neutral", label: "stIngested" },
  approved: { tone: "success", label: "stApproved" },
  rejected: { tone: "danger", label: "stRejected" },
  dismissed: { tone: "neutral", label: "stDismissed" },
  regenerating: { tone: "info", label: "stRegenerating" },
};

export function StatusBadge({
  status,
  label,
}: {
  status: string;
  label?: string;
}) {
  const t = useT(KIT_MESSAGES);
  const key = (status || "").toLowerCase();
  const known = STATUS_TONE[key];
  const m = known ? { tone: known.tone, label: t(known.label) } : { tone: "neutral" as Tone, label: status };
  const spin = key === "running" || key === "regenerating" || key === "retrying";
  return (
    <Badge tone={m.tone} dot={!spin}>
      {spin && (
        <Loader2
          size={10}
          style={{ animation: "spin 1s linear infinite", flexShrink: 0 }}
        />
      )}
      {label ?? m.label}
    </Badge>
  );
}

// ── Spinner ───────────────────────────────────────────────────────────────────
export function Spinner({ size = 16, color = K.accent }: { size?: number; color?: string }) {
  return (
    <Loader2
      size={size}
      style={{ animation: "spin 1s linear infinite", color }}
    />
  );
}

export function LoadingScreen({ message }: { message?: string }) {
  const t = useT(KIT_MESSAGES);
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        minHeight: 300,
        gap: 10,
      }}
    >
      <Spinner size={22} />
      <span style={{ fontSize: TYPE.small, color: K.muted, fontFamily: sans }}>{message ?? t("loadingScreen")}</span>
    </div>
  );
}

// ── Skeleton ────────────────────────────────────────────────────────────────
// Shimmer keyframes are injected once via <SkeletonStyle/>; mount it near the top of any page
// that uses skeletons (idempotent — a page may mount more than one).
export function SkeletonStyle() {
  return (
    <style>{`
      @keyframes kit-shimmer { 0% { background-position: -200px 0; } 100% { background-position: calc(200px + 100%) 0; } }
      @keyframes spin { to { transform: rotate(360deg); } }
    `}</style>
  );
}

export function SkeletonBar({
  w = "100%",
  h = 12,
  r = 6,
  style = {},
}: {
  w?: number | string;
  h?: number;
  r?: number;
  style?: React.CSSProperties;
}) {
  return (
    <div
      style={{
        width: w,
        height: h,
        borderRadius: r,
        background: `linear-gradient(90deg, ${K.line2} 25%, ${K.line} 37%, ${K.line2} 63%)`,
        backgroundSize: "400px 100%",
        animation: "kit-shimmer 1.4s ease infinite",
        ...style,
      }}
    />
  );
}

export function TableSkeleton({ rows = 6, cols = 4 }: { rows?: number; cols?: number }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SkeletonStyle />
      {Array.from({ length: rows }).map((_, r) => (
        <div key={r} style={{ display: "flex", gap: SPACE.md }}>
          {Array.from({ length: cols }).map((_, c) => (
            <SkeletonBar key={c} w={c === 0 ? "40%" : "20%"} h={14} />
          ))}
        </div>
      ))}
    </div>
  );
}

// ── EmptyState ──────────────────────────────────────────────────────────────
// Superset of both legacy signatures: admin was { title, body }, portal was { icon, title, sub,
// action }. The kit accepts icon?/title/description?/action? and the shims adapt the old names.
export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
}) {
  return (
    <div
      data-testid="kit-empty-state"
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        textAlign: "center",
        padding: `${SPACE["4xl"]} ${SPACE.xl}`,
        gap: 10,
        color: K.muted,
        fontFamily: sans,
      }}
    >
      <div style={{ color: K.muted2 }}>{icon ?? <ClipboardList size={30} />}</div>
      <div style={{ fontSize: TYPE.h3, fontWeight: 600, color: K.ink }}>{title}</div>
      {description && (
        <div style={{ fontSize: TYPE.small, color: K.muted, maxWidth: 420 }}>{description}</div>
      )}
      {action && <div style={{ marginTop: 6 }}>{action}</div>}
    </div>
  );
}

// ── ErrorState ──────────────────────────────────────────────────────────────
export function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  const t = useT(KIT_MESSAGES);
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        textAlign: "center",
        padding: `${SPACE["3xl"]} ${SPACE.xl}`,
        gap: SPACE.md,
        fontFamily: sans,
      }}
    >
      <AlertTriangle size={28} style={{ color: K.danger }} />
      <div style={{ fontSize: TYPE.small, color: K.body, maxWidth: 440 }}>{message}</div>
      {onRetry && (
        <button
          onClick={onRetry}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "7px 14px",
            borderRadius: RADIUS.pill,
            border: `1px solid ${K.line}`,
            background: K.card,
            color: K.ink3,
            fontSize: TYPE.caption,
            fontWeight: 600,
            cursor: "pointer",
            fontFamily: sans,
          }}
        >
          <RefreshCw size={13} /> {t("retry")}
        </button>
      )}
    </div>
  );
}

// ── PageHeader ────────────────────────────────────────────────────────────────
// AA-1199 (S300 audit Q6): the title is the page's one <h1> and names the browser tab (data-kit-page-title /
// data-kit-page-section, PageHeaderParts.tsx; the ShellFrame of an app that passes `appName` reads them). The actions
// share one button size (ButtonSizeScope, "md").
// v2 (S300 audit P2-06, K-7): `title` may be left out: the header then shows the route's name in the app's IA (the
// shell's PageIaProvider, the nav label), so the nav, the crumb and the h1 cannot drift; `back` puts "← Back to <list>"
// above the title of a detail page (instead of an in-page crumb trail).
export { plainTitle, PageIaProvider, usePageIa, type PageIa, type PageBack } from "./PageHeaderParts";

export function PageHeader({
  title: titleProp,
  breadcrumbs,
  back,
  description,
  actions,
  documentTitle,
  section: sectionProp,
}: {
  /** The page name. Leave it out on a page of the app's nav: the IA label is the title. */
  title?: React.ReactNode;
  breadcrumbs?: Crumb[];
  /** A detail page's way back to its list ("Back to Supply copy"). */
  back?: PageBack;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  /** The page name in the browser tab when `title` is not plain text (or should read shorter). */
  documentTitle?: string;
  /** The section in the browser tab ("Money", "Pipeline"); default the first breadcrumb. */
  section?: string;
}) {
  // Description AND actions = the "stack" kind (its actions get their own row on a phone, S241). Layout: CSS classes
  // (PageHeaderStyles.tsx, AA-1131), so the server HTML is right on a phone and an inline style never wins over it.
  const stack = !!description && !!actions;
  const ia = usePageIa();
  const title = titleProp ?? ia?.title ?? "";
  const section = sectionProp ?? (titleProp === undefined ? ia?.section ?? undefined : undefined);
  return (
    <>
      <PageHeaderStyles />
      <div
        className={stack ? "aa-page-header aa-page-header--stack" : "aa-page-header"}
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: SPACE.lg,
          marginBottom: space(5),
          fontFamily: sans,
          // Wrap on narrow screens so the actions drop below the title instead of overlapping it
          // (AA-752: at 390px the title and the action buttons were colliding).
          flexWrap: "wrap",
        }}
      >
        <div className="aa-page-header-text" style={{ minWidth: 0 }}>
          {back && <HeaderBack back={back} />}
          {breadcrumbs && breadcrumbs.length > 0 && <HeaderCrumbs items={breadcrumbs} />}
          <h1
            {...titleHooks(title, documentTitle, section, breadcrumbs)}
            style={{
              margin: 0,
              fontFamily: serif,
              fontSize: TYPE.h1,
              fontWeight: 600,
              color: K.ink,
              letterSpacing: "-0.01em",
            }}
          >
            {title}
          </h1>
          {description && (
            <div style={{ fontSize: TYPE.small, color: K.muted, marginTop: 6 }}>{description}</div>
          )}
        </div>
        {actions && (
          <div className="aa-page-header-actions" style={{ display: "flex", gap: SPACE.sm, flexShrink: 0, alignItems: "center", flexWrap: "wrap" }}>
            <ButtonSizeScope size="md">{actions}</ButtonSizeScope>
          </div>
        )}
      </div>
    </>
  );
}

// ── Tabs ──────────────────────────────────────────────────────────────────────
// The kit Tabs live in ./Tabs (Tabs v2: links variant, URL param, "More" overflow); re-exported here so every barrel
// that does `export * from "./core/primitives"` keeps exporting them.
export { Tabs, tabStripMask, scrollToShow, type TabItem } from "./Tabs";

// ── ScrollX (S243) ────────────────────────────────────────────────────────────
// Horizontal-scroll wrapper for a plain <table> that is wider than a phone: the table keeps every
// column (give it a `minWidth`), the wrapper scrolls on its own so the page never scrolls sideways
// (lesson S221/S239), and a visible hint says so — but only while the content really overflows
// (measured with a ResizeObserver; a phone's overlay scrollbar is invisible until you touch it).
// The scroll region is keyboard-focusable while it overflows.
export function ScrollX({
  children,
  testId,
  hint: hintProp,
}: {
  children: React.ReactNode;
  testId?: string;
  hint?: string;
}) {
  const t = useT(KIT_MESSAGES);
  const hint = hintProp ?? t("scrollHint");
  const ref = useRef<HTMLDivElement>(null);
  const [overflows, setOverflows] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const measure = () => setOverflows(el.scrollWidth > el.clientWidth + 1);
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    if (el.firstElementChild) ro.observe(el.firstElementChild);
    return () => ro.disconnect();
  }, []);
  return (
    <div style={{ minWidth: 0, maxWidth: "100%" }}>
      <div
        ref={ref}
        data-testid={testId}
        data-overflows={overflows ? "true" : "false"}
        data-kit-scroll=""
        tabIndex={overflows ? 0 : undefined}
        role={overflows ? "region" : undefined}
        aria-label={overflows ? hint : undefined}
        style={{ overflowX: "auto", minWidth: 0, maxWidth: "100%" }}
      >
        {children}
      </div>
      {overflows && (
        <div
          data-testid={testId ? `${testId}-scroll-hint` : undefined}
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            marginTop: 6,
            fontSize: TYPE.caption,
            color: K.muted,
            fontFamily: sans,
          }}
        >
          <ArrowLeftRight size={12} aria-hidden /> {hint}
        </div>
      )}
    </div>
  );
}

// ── InfoTip (S243, AA-858) ────────────────────────────────────────────────────
// A small (i) button that explains something in a short tooltip — e.g. where a number comes from.
// One pattern for mouse, keyboard and touch:
//   - mouse: hover shows it (the pointer can move onto the bubble, WCAG 1.4.13), a click keeps it open, a second
//     click (or Escape / a click elsewhere) closes it; a press inside the bubble keeps it open (text can be selected);
//   - keyboard: Tab to the button shows it (focus-visible), Enter/Space keeps it open, Escape closes it;
//   - touch: a tap opens it, a second tap or a tap elsewhere closes it.
// The text is always in the DOM (hidden while closed) and tied to the button with aria-describedby, so a
// screen reader reads it with the button. The hit area is 24 px (WCAG 2.5.8) for a 12 px icon. The bubble is `position: fixed`, clamped to the viewport, so it is
// never clipped by a scrolling table and never widens the page (lesson S221/S239); it follows its button on scroll.
export function InfoTip({
  text,
  label: labelProp,
  size = 12,
  testId = "info-tip",
}: {
  text: string;
  /** Accessible name of the button (the text itself is its description). */
  label?: string;
  size?: number;
  testId?: string;
}) {
  const tk = useT(KIT_MESSAGES);
  const label = labelProp ?? tk("moreInfo");
  const tipId = useId();
  const btnRef = useRef<HTMLButtonElement>(null);
  const tipRef = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);

  // A hover close waits a moment so the pointer can cross from the button onto the bubble.
  const hoverTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Set while the pointer is pressed inside the bubble: that press blurs the button but must not close the tip.
  const pressInTip = useRef(false);
  const cancelHoverClose = useCallback(() => {
    if (hoverTimer.current) clearTimeout(hoverTimer.current);
    hoverTimer.current = null;
  }, []);

  const close = useCallback(() => {
    cancelHoverClose();
    setOpen(false);
    setPinned(false);
  }, [cancelHoverClose]);

  const hoverLeave = (e: React.PointerEvent) => {
    if (e.pointerType !== "mouse" || pinned) return;
    cancelHoverClose();
    hoverTimer.current = setTimeout(() => setOpen(false), 150);
  };

  useEffect(() => cancelHoverClose, [cancelHoverClose]);

  // Place the bubble under the button (above it when there is no room), inside the viewport. Written straight to
  // the bubble's style (measured after it is shown, before paint), so no extra render; redone on scroll / resize
  // so it follows its button (a keyboard focus that scrolls the page must not close it).
  const place = useCallback(() => {
    const btn = btnRef.current;
    const tip = tipRef.current;
    if (!btn || !tip || tip.hidden) return;
    const r = btn.getBoundingClientRect();
    const vw = document.documentElement.clientWidth || window.innerWidth;
    const vh = window.innerHeight;
    const w = tip.offsetWidth;
    const h = tip.offsetHeight;
    const left = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), Math.max(8, vw - w - 8));
    const below = r.bottom + 6;
    const top = below + h > vh - 8 && r.top - 6 - h >= 8 ? r.top - 6 - h : below;
    tip.style.left = `${Math.round(left)}px`;
    tip.style.top = `${Math.round(top)}px`;
    tip.style.visibility = "visible";
  }, []);

  useLayoutEffect(() => {
    if (open) place();
  }, [open, text, place]);

  // While open: Escape or a press outside closes it; a scroll or a resize moves it with its button.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    const onDown = (e: PointerEvent) => {
      const t = e.target as Node | null;
      if (t && (btnRef.current?.contains(t) || tipRef.current?.contains(t))) return;
      close();
    };
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown, true);
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onDown, true);
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open, close, place]);

  return (
    <span
      data-testid={testId}
      style={{ display: "inline-flex", alignItems: "center", verticalAlign: "middle", flexShrink: 0 }}
    >
      <button
        ref={btnRef}
        type="button"
        aria-label={label}
        aria-describedby={tipId}
        data-testid={`${testId}-button`}
        onPointerEnter={(e) => {
          if (e.pointerType !== "mouse") return;
          cancelHoverClose();
          setOpen(true);
        }}
        onPointerLeave={hoverLeave}
        onFocus={(e) => {
          let keyboard = false;
          try {
            keyboard = e.currentTarget.matches(":focus-visible");
          } catch {
            keyboard = false;
          }
          if (keyboard) setOpen(true);
        }}
        onBlur={(e) => {
          const to = e.relatedTarget as Node | null;
          if (pressInTip.current || (to && tipRef.current?.contains(to))) {
            pressInTip.current = false;
            setPinned(true);
            return;
          }
          close();
        }}
        onClick={() => {
          if (pinned) {
            close();
          } else {
            setOpen(true);
            setPinned(true);
          }
        }}
        style={{
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          // 24 px hit area, same footprint as the 12 px icon: the 4 px gap to the label is kept and the hit area
          // reaches only 2 px into the label, so a focus ring does not cover its last letter.
          padding: 6,
          margin: "-6px -6px -6px -2px",
          border: "none",
          borderRadius: 999,
          background: "transparent",
          color: open ? K.ink : K.muted2,
          cursor: "help",
          lineHeight: 0,
          font: "inherit",
        }}
      >
        <Info size={size} aria-hidden />
      </button>
      <span
        ref={tipRef}
        id={tipId}
        role="tooltip"
        data-testid={`${testId}-text`}
        hidden={!open}
        onPointerEnter={(e) => {
          if (e.pointerType === "mouse") cancelHoverClose();
        }}
        onPointerLeave={hoverLeave}
        onPointerDown={() => {
          pressInTip.current = true;
        }}
        onPointerUp={() => {
          pressInTip.current = false;
        }}
        style={{
          position: "fixed",
          top: 0,
          left: 0,
          visibility: "hidden",
          zIndex: 1000,
          width: "max-content",
          maxWidth: "min(300px, calc(100vw - 16px))",
          padding: "8px 10px",
          borderRadius: 8,
          background: K.ink,
          color: K.card,
          fontFamily: sans,
          fontSize: TYPE.caption,
          fontWeight: 400,
          lineHeight: 1.45,
          letterSpacing: "normal",
          textTransform: "none",
          textAlign: "left",
          whiteSpace: "normal",
          overflowWrap: "anywhere",
          boxShadow: K.elev2,
          pointerEvents: "auto",
        }}
      >
        {text}
      </span>
    </span>
  );
}

// Re-export the dismiss icon so pages can build their own close buttons consistently.
export { X as CloseIcon };
