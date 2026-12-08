// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KpiTile.tsx
// AA-994 S4a — the dashboard / list KPI tile, upstreamed from AA-Booking `ui/booking/KpiTile.tsx`: a label, a big
// tabular value in the display font, and an optional hint line with a tone. `value === undefined` draws a skeleton
// bar (loading); `null` draws "—".
//
// Additions over the Booking tile, so the CIS-local `Kpi` helpers can switch to it: `size="sm"` (a dense tile for a
// row of six), `valueTone` (a margin in red / green), `info` (an InfoTip next to the label saying where the number
// comes from) and `testId`.
//
// AA-1234 (v2, every addition optional; a v1 call site keeps its structure, lines and links):
// - `href`: the tile opens the list its number counts (a real link: the KitLinkProvider's, or `linkAs`, else <a>). The
//   InfoTip button cannot sit inside a link, so with `href` the `info` text is the link's description
//   (aria-describedby on a hidden node, read by screen readers) and its title (the mouse tooltip).
// - a number `value` is written with the UI language's digit grouping ("4,859"; vi "4.859"); `decimals` caps the
//   decimals (default 2), `unit` follows the number ("%", "USD"). A string or ReactNode value is drawn as given. This
//   is the one visible change for a v1 call site that passes a number: 1234 now reads "1,234".
// - `delta`: the change against a past period, with an arrow and words for a screen reader; green when it moved the
//   good way (`good: "up"` or `"down"`), red the bad way, grey for `good: "none"` or no change.
// - `target`: the goal the app reads from its settings (never typed in the page: thresholds are editable in admin).
//   The tile shows "Target 5,000 · 97% of target" with a thin bar, and "Edit target" only when the app passes
//   `editHref` (the settings page, for a person allowed to change it).
// - `trend`: a sparkline of the last points (oldest first); `null` keeps its room while loading; fewer than 2 points
//   draw nothing. `notEnoughData`: the value is "—" and the hint says "Not enough data yet" (or the given text):
//   never a 0 that is not a real zero.
// - No layout shift while loading: the line under the value (hint / delta) is drawn in both states or in neither.
//   It is there when the tile has a `hint` (shown as given while loading, like v1), a `delta` (a skeleton until the
//   number comes) or `reserveHint` (an empty line kept for a hint that only arrives with the data, or for a value that
//   may turn into "not enough data"); a hintless v1 tile has no such line, loading or loaded. The sparkline keeps its
//   room while `trend` is null.
//
// S308 visual refresh v2 (direction A+, the KPI treatment of direction C): the value is Poppins 600 with tabular
// numerals at 30 px (TYPE.metric; "sm" 20 px), not the display serif; the tile has a 3px edge on top in its tone and
// the elevation of a card (K.elev1); `icon` sits in a small tile tinted in the tone, left of the label. The tone is
// `tone`, else `valueTone`, else the accent (a tenant's accent on its own pages).

import { useId, type CSSProperties, type ReactNode } from "react";
import { ArrowDownRight, ArrowRight, ArrowUpRight } from "lucide-react";
import { InfoTip, SkeletonBar, SkeletonStyle, TONE, type Tone } from "./primitives";
import { K, TYPE, RADIUS, sans, SPACE, alpha } from "./tokens";
import { formatNumber } from "./format";
import { KIT_MESSAGES } from "./kit.messages";
import { NEEDS_MESSAGES } from "./needsYouNow.messages";
import { KitLink, type KitLinkComponent } from "./KitLink";
import { useLang, useT } from "./useI18n";

/** Hint / value text colour per tone (the TONE foregrounds; neutral is the muted grey, not the pill grey). */
function toneColour(tone: Tone): string {
  return tone === "neutral" ? K.muted : TONE[tone].fg;
}

export type KpiDelta = {
  /** The change, in the value's unit (or in percent with `percent`). */
  value: number;
  /** Against what ("vs last week"). */
  label?: string;
  /** Which way is good: "up" (default) colours a rise green, "down" a fall green, "none" keeps it grey. */
  good?: "up" | "down" | "none";
  /** The change is a percentage ("+4.5%"). */
  percent?: boolean;
};

export type KpiTarget = {
  /** The goal, in the value's unit. */
  value: number;
  /** The settings page where the target is changed; shown only to a person allowed to change it. */
  editHref?: string;
};

/** Which tone a delta takes: green the good way, red the bad way, grey when flat or with no good direction. */
export function deltaTone(delta: Pick<KpiDelta, "value" | "good">): Tone {
  const good = delta.good ?? "up";
  if (!delta.value || good === "none") return "neutral";
  return (delta.value > 0) === (good === "up") ? "success" : "danger";
}

/** The points of a sparkline in a 100 x `h` box (x spread evenly, y scaled to the range; a flat line in the middle). */
export function sparkPoints(values: readonly number[], h = 24): [number, number][] {
  const v = values.filter((x) => Number.isFinite(x));
  if (v.length < 2) return [];
  const min = Math.min(...v);
  const max = Math.max(...v);
  const pad = 2;
  return v.map((x, i) => {
    const px = (i / (v.length - 1)) * 100;
    const py = max === min ? h / 2 : pad + (1 - (x - min) / (max - min)) * (h - 2 * pad);
    return [Math.round(px * 100) / 100, Math.round(py * 100) / 100];
  });
}

const SPARK_H = 24;

function Sparkline({ values, label }: { values: readonly number[]; label: string }) {
  const pts = sparkPoints(values, SPARK_H);
  if (!pts.length) return <div style={{ height: SPARK_H }} />;
  const line = pts.map(([x, y]) => `${x},${y}`).join(" ");
  const area = `0,${SPARK_H} ${line} 100,${SPARK_H}`;
  return (
    <svg role="img" aria-label={label} data-kit-kpi-spark="" viewBox={`0 0 100 ${SPARK_H}`} preserveAspectRatio="none"
      width="100%" height={SPARK_H} style={{ display: "block", overflow: "visible" }}>
      <polygon points={area} style={{ fill: alpha(K.accent, 14), stroke: "none" }} />
      <polyline points={line} vectorEffect="non-scaling-stroke"
        style={{ fill: "none", stroke: K.accent, strokeWidth: 1.75, strokeLinejoin: "round", strokeLinecap: "round" }} />
    </svg>
  );
}

export type KpiTileProps = {
  label: string;
  /** undefined: loading (skeleton); null: no value ("—"); a number is grouped ("4,859"). */
  value: ReactNode | undefined | null;
  hint?: ReactNode;
  hintTone?: Tone;
  /** Keep the hint line in every state, empty when there is nothing to say: set it when the hint (or the "not enough
   *  data" words) only arrives with the data, so the tile does not change height when it loads. */
  reserveHint?: boolean;
  /** Colour of the value; default ink. */
  valueTone?: Tone;
  /** A small icon in a tile tinted in the tone, left of the label. */
  icon?: ReactNode;
  /** The tile's tone: the 3px edge on top and the icon tile. Default `valueTone`, else the accent. */
  tone?: Tone;
  /** Where the number comes from: an InfoTip next to the label (with `href`: the link's description and title). */
  info?: string;
  /** "md" (default) 30px value, 20px padding; "sm" 20px value for dense rows. */
  size?: "md" | "sm";
  /** The list this number counts: the tile is a link to it. */
  href?: string;
  /** The link component (default the KitLinkProvider's, else <a>). */
  linkAs?: KitLinkComponent;
  /** Most decimals of a number value (default 2, trailing zeros dropped). */
  decimals?: number;
  /** After a number value ("%", "USD", "d"). */
  unit?: string;
  delta?: KpiDelta;
  target?: KpiTarget;
  /** Sparkline points, oldest first; null = loading (room kept); leave it out for no sparkline. */
  trend?: readonly number[] | null;
  /** The number cannot be computed yet: "—" and "Not enough data yet" (or this text). */
  notEnoughData?: boolean | string;
  testId?: string;
  style?: CSSProperties;
  /** For Tailwind apps (Booking); inline-style apps leave it out. */
  className?: string;
};

type Fmt = (n: number) => string;

/** A number with its unit ("4,859", "2.4 d", "97%"). */
function withUnit(n: number, fmt: Fmt, unit: string | undefined): string {
  if (!unit) return fmt(n);
  return unit === "%" ? `${fmt(n)}%` : `${fmt(n)} ${unit}`;
}

/** The finite number of a value, else null (a ReactNode value is drawn as given). */
function numberOf(value: ReactNode | undefined | null): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** What the value area shows once loaded: a dash for no value or not enough data, a formatted number, or the node. */
function shownValue(p: Pick<KpiTileProps, "value" | "unit" | "notEnoughData">, fmt: Fmt): ReactNode {
  if (p.notEnoughData || p.value === null) return "—";
  const n = numberOf(p.value);
  return n === null ? p.value : withUnit(n, fmt, p.unit);
}

function valueColour(valueTone: Tone | undefined, noData: boolean): string {
  if (noData) return K.muted;
  return valueTone ? toneColour(valueTone) : K.ink;
}

/** The icon in a small tile tinted in the tile's tone (soft fill, 1px tone border, tone colour). */
function KpiIcon({ tone, sm, children }: { tone: Tone; sm: boolean; children: ReactNode }) {
  const t = TONE[tone];
  const box = sm ? 22 : 28;
  return (
    <span aria-hidden="true" data-kit-kpi-icon={tone} style={{
      display: "inline-grid", placeItems: "center", flexShrink: 0, width: box, height: box, borderRadius: RADIUS.md,
      background: t.bg, color: t.fg, border: `1px solid ${t.border}`, boxSizing: "border-box",
    }}>
      {children}
    </span>
  );
}

function KpiLabelRow({ label, sm, info, linked, icon, tone, testId }: {
  label: string; sm: boolean; info?: string; linked: boolean; icon?: ReactNode; tone: Tone; testId?: string;
}) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, minWidth: 0 }}>
      {icon && <KpiIcon tone={tone} sm={sm}>{icon}</KpiIcon>}
      <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, minWidth: 0 }}>
        <span
          title={label}
          style={{
            fontSize: sm ? TYPE.caption : TYPE.small,
            color: K.muted,
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
            minWidth: 0,
          }}
        >
          {label}
        </span>
        {info && !linked && <InfoTip text={info} testId={testId ? `${testId}-info` : "kpi-info"} />}
      </span>
    </div>
  );
}

function KpiValue({ loading, sm, colour, children }: { loading: boolean; sm: boolean; colour: string; children: ReactNode }) {
  const t = useT(KIT_MESSAGES);
  return (
    <div
      data-kit-kpi-value=""
      style={{
        fontFamily: sans,
        fontSize: sm ? TYPE.h2 : TYPE.metric,
        fontWeight: 600,
        lineHeight: 1,
        letterSpacing: "-0.01em",
        color: colour,
        fontVariantNumeric: "tabular-nums",
        minWidth: 0,
        overflowWrap: "anywhere",
      }}
    >
      {loading ? (
        <div role="status" aria-label={t("loading")}>
          <SkeletonStyle />
          <SkeletonBar w={64} h={sm ? 20 : 30} />
        </div>
      ) : (
        children
      )}
    </div>
  );
}

/** The change against a past period: an arrow, the direction in words for a screen reader, the signed number. */
function KpiDeltaView({ delta, decimals }: { delta: KpiDelta; decimals?: number }) {
  const tn = useT(NEEDS_MESSAGES);
  const lang = useLang();
  const tone = deltaTone(delta);
  const dir = Math.sign(delta.value);
  const Icon = dir > 0 ? ArrowUpRight : dir < 0 ? ArrowDownRight : ArrowRight;
  const word = dir > 0 ? tn("kpiDeltaUp") : dir < 0 ? tn("kpiDeltaDown") : tn("kpiDeltaFlat");
  const n = formatNumber(delta.value, lang, { maxDecimals: delta.percent ? 1 : decimals, signed: true });
  return (
    <span data-kit-kpi-delta={tone} style={{ display: "inline-flex", alignItems: "center", gap: SPACE["2xs"], color: toneColour(tone), fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
      <Icon size={13} aria-hidden="true" />
      <span style={SR_ONLY}>{word} </span>
      {delta.percent ? `${n}%` : n}
      {delta.label && <span style={{ color: K.muted, fontWeight: 400 }}>&nbsp;{delta.label}</span>}
    </span>
  );
}

/** True when the tile draws the line under the value. The same answer loading and loaded (no layout shift): a hint,
 *  a delta, or `reserveHint`; "not enough data" brings it too (a caller whose value may end there sets `reserveHint`). */
export function hasMetaLine(p: Pick<KpiTileProps, "hint" | "delta" | "reserveHint">, noData: boolean): boolean {
  return p.hint != null || !!p.delta || !!p.reserveHint || noData;
}

/** The line under the value: the delta, then the hint (or "not enough data"). While loading the hint is shown as
 *  given (as v1 did); with a delta and no hint a skeleton bar stands for the number to come. */
function KpiMeta({ loading, delta, decimals, noData, hint, hintTone }: {
  loading: boolean; delta?: KpiDelta; decimals?: number; noData: string | null; hint?: ReactNode; hintTone: Tone;
}) {
  const showDelta = !!delta && !noData && Number.isFinite(delta.value);
  const hintEl = hint != null && <span style={{ color: toneColour(hintTone) }}>{hint}</span>;
  const after = noData ? <span data-kit-kpi-nodata="" style={{ color: K.muted }}>{noData}</span> : hintEl;
  let body: ReactNode;
  if (!loading) {
    body = <>{showDelta && delta && <KpiDeltaView delta={delta} decimals={decimals} />}{after}</>;
  } else {
    body = hint != null ? hintEl : delta ? <SkeletonBar w={96} h={10} /> : null;
  }
  return (
    <div data-kit-kpi-meta="" style={{ display: "flex", alignItems: "center", gap: SPACE.sm, flexWrap: "wrap", minHeight: 16, fontSize: TYPE.caption }}>
      {body}
    </div>
  );
}

/** The sparkline slot: a skeleton while loading (or `trend` null), empty room with no data, else the line. */
function KpiSpark({ trend, loading, noData, fmt }: { trend: readonly number[] | null; loading: boolean; noData: boolean; fmt: Fmt }) {
  const tn = useT(NEEDS_MESSAGES);
  if (loading || trend === null) {
    return <div style={{ height: SPARK_H }}><SkeletonBar w="100%" h={SPARK_H} r={RADIUS.sm} /></div>;
  }
  if (noData || trend.length < 2) return <div style={{ height: SPARK_H }} />;
  return <Sparkline values={trend} label={tn("kpiTrend", trend.length, fmt(trend[0]), fmt(trend[trend.length - 1]))} />;
}

/** "Target 5,000 · 97% of target" with a thin bar, and "Edit target" when the app passes `editHref`. */
function KpiTargetLine({ target, value, unit, fmt, linkAs, testId }: {
  target: KpiTarget; value: number | null; unit?: string; fmt: Fmt; linkAs?: KitLinkComponent; testId?: string;
}) {
  const tn = useT(NEEDS_MESSAGES);
  const lang = useLang();
  const pct = value !== null && target.value > 0 ? (value / target.value) * 100 : null;
  return (
    <div data-kit-kpi-target="" style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, fontSize: TYPE.caption, color: K.muted }}>
      <div aria-hidden="true" style={{ height: 4, borderRadius: RADIUS.pill, background: K.line2, overflow: "hidden" }}>
        <div style={{ width: `${Math.max(0, Math.min(100, pct ?? 0))}%`, height: "100%", borderRadius: RADIUS.pill, background: K.accent }} />
      </div>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: SPACE.sm, flexWrap: "wrap" }}>
        <span>
          {tn("kpiTarget", withUnit(target.value, fmt, unit))}
          {pct !== null && ` · ${tn("kpiOfTarget", `${formatNumber(pct, lang, { maxDecimals: 0 })}%`)}`}
        </span>
        {target.editHref && (
          <KitLink linkAs={linkAs} href={target.editHref} data-testid={testId ? `${testId}-edit-target` : "kpi-edit-target"}
            style={{ color: K.accentDeep, fontWeight: 600, textDecoration: "none" }}>
            {tn("kpiEditTarget")}
          </KitLink>
        )}
      </div>
    </div>
  );
}

/** The tile's tone: `tone`, else `valueTone`, else the accent. */
export function kpiTone(p: Pick<KpiTileProps, "tone" | "valueTone">): Tone {
  return p.tone ?? p.valueTone ?? "accent";
}

function boxStyle(sm: boolean, tone: Tone, style: CSSProperties | undefined): CSSProperties {
  return {
    display: "flex",
    flexDirection: "column",
    gap: sm ? SPACE.xs : SPACE.sm,
    minWidth: 0,
    padding: sm ? "10px 14px" : 20,
    borderRadius: sm ? RADIUS.md : RADIUS.lg,
    border: `1px solid ${K.line}`,
    borderTop: `3px solid ${TONE[tone].solid}`,
    background: K.card,
    boxShadow: K.elev1,
    fontFamily: sans,
    ...style,
  };
}

/** The not-enough-data words: the given text, else the kit sentence; null when the number is there. */
function noDataText(notEnoughData: boolean | string | undefined, fallback: string): string | null {
  if (!notEnoughData) return null;
  return typeof notEnoughData === "string" ? notEnoughData : fallback;
}

export function KpiTile(props: KpiTileProps) {
  const { label, value, hint, hintTone = "neutral", valueTone, icon, info, size = "md", href, linkAs, decimals, unit,
    delta, target, trend, testId, style, className } = props;
  const tn = useT(NEEDS_MESSAGES);
  const infoId = useId();
  const lang = useLang();
  const sm = size === "sm";
  const noData = noDataText(props.notEnoughData, tn("kpiNotEnough"));
  const loading = value === undefined && !noData;
  const fmt: Fmt = (n) => formatNumber(n, lang, { maxDecimals: decimals });
  const num = noData ? null : numberOf(value);
  const tone = kpiTone(props);
  const main = (
    <>
      <KpiLabelRow label={label} sm={sm} info={info} linked={!!href} icon={icon} tone={tone} testId={testId} />
      <KpiValue loading={loading} sm={sm} colour={valueColour(valueTone, !!noData)}>{shownValue(props, fmt)}</KpiValue>
      {hasMetaLine(props, !!noData) && (
        <KpiMeta loading={loading} delta={delta} decimals={decimals} noData={noData} hint={hint} hintTone={hintTone} />
      )}
      {trend !== undefined && <KpiSpark trend={trend} loading={loading} noData={!!noData} fmt={fmt} />}
    </>
  );
  const targetEl = target
    ? <KpiTargetLine target={target} value={num} unit={unit} fmt={fmt} linkAs={linkAs} testId={testId} />
    : null;
  const box = boxStyle(sm, tone, style);
  if (!href) {
    return (
      <div data-testid={testId} data-kit-kpi="" className={className} style={box}>
        {main}
        {targetEl}
      </div>
    );
  }
  // With `href` the number and its words are the link; the target line (with its own "Edit target" link) sits under
  // it, outside the link, so no link is nested in another. `info` is the link's description: a hidden node that
  // aria-describedby reads (a screen reader announces it after the link's name), and the title for a mouse.
  return (
    <div data-testid={testId} data-kit-kpi="" data-kit-kpi-link="" className={className} style={box}>
      <KitLink linkAs={linkAs} href={href} title={info} aria-describedby={info ? infoId : undefined}
        data-testid={testId && `${testId}-link`}
        style={{ display: "flex", flexDirection: "column", gap: box.gap, minWidth: 0, color: "inherit", textDecoration: "none", borderRadius: RADIUS.sm }}>
        {main}
      </KitLink>
      {info && <span id={infoId} hidden data-kit-kpi-info="">{info}</span>}
      {targetEl}
    </div>
  );
}

/** Visually hidden, read by a screen reader (the delta's direction in words). */
const SR_ONLY: CSSProperties = {
  position: "absolute", width: 1, height: 1, padding: 0, margin: 0, overflow: "hidden", clip: "rect(0, 0, 0, 0)",
  whiteSpace: "nowrap", border: 0,
};
