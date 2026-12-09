// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/Sparkline.tsx
// AA-1232 (S300 UI audit P1-09, B8-6, Q14) — the kit sparkline: a small trend line beside a number, in every app.
//
// A sparkline is a picture of numbers the row already states, so it is hidden from assistive technology and never a
// tab stop: the drawing is an `<svg aria-hidden="true" focusable="false">` (plain SVG, no chart library: a Recharts
// surface inside an `aria-hidden` wrapper still took focus, 37 invisible tab stops on Platform › Delivery and 5 on
// Overview), and a visually hidden text summary says the same in words ("Trend over 12 points, from 3.1 to 4.2"). Pass
// `summary` for better words, `format` to write the numbers like the row does. Fewer than two numbers draw an empty
// box of the same size (no layout shift) and no summary.
//
// - `values`: oldest first; a null / NaN is a gap the line steps over (the x position of each point is its index, so
//   a missing week keeps its place).
// - `min` / `max`: the y range (default the range of the values and the marks); `marks`: horizontal limit lines in a
//   status tone (warning dashed, danger solid by default), e.g. a resource's warn and crit levels. A limit is a
//   status, never a series colour.
// - `color`: the line, default the first chart slot (core/chart.ts CHART_SERIES); `area` fills under the line.
// - `width` / `height`: the box (default 100% x 24 px); the drawing stretches to it.

import type { CSSProperties } from "react";
import { CHART_SERIES } from "./chart";
import { STATUS, alpha } from "./tokens";
import { formatNumber } from "./format";
import { CHART_MESSAGES } from "./chart.messages";
import { useLang, useT } from "./useI18n";

export type SparkMark = {
  /** The y value of the line, in the values' unit. */
  value: number;
  /** "warning" (dashed by default) or "danger" (solid by default). */
  tone: "warning" | "danger";
  dashed?: boolean;
};

export type SparkDomain = { min?: number; max?: number };

const PAD = 2;

/** The finite numbers of a sparkline (a null, NaN or Infinity is a gap). */
export function sparkNumbers(values: readonly (number | null | undefined)[]): number[] {
  return values.filter((x): x is number => typeof x === "number" && Number.isFinite(x));
}

/** The y range of a sparkline: the given min / max, else the range of the values and the extra levels (the marks). */
export function sparkRange(values: readonly (number | null | undefined)[], domain: SparkDomain = {},
  extra: readonly number[] = []): [number, number] | null {
  const v = [...sparkNumbers(values), ...extra.filter((x) => Number.isFinite(x))];
  if (!v.length) return null;
  return [domain.min ?? Math.min(...v), domain.max ?? Math.max(...v)];
}

/** The y of `x` in a box of height `h` over the range [lo, hi] (inside a 2 px pad, clamped; a flat range is the middle). */
export function sparkY(x: number, [lo, hi]: [number, number], h: number): number {
  if (hi <= lo) return h / 2;
  const t = Math.min(1, Math.max(0, (x - lo) / (hi - lo)));
  return Math.round((PAD + (1 - t) * (h - 2 * PAD)) * 100) / 100;
}

/** The points of a sparkline in a 100 x `h` box: x spread by index over the whole series (a gap keeps its place), y
 *  scaled to the range (a flat line in the middle). Fewer than two finite numbers: no points. */
export function sparkPoints(values: readonly (number | null | undefined)[], h = 24, domain: SparkDomain = {},
  extra: readonly number[] = []): [number, number][] {
  if (sparkNumbers(values).length < 2) return [];
  const range = sparkRange(values, domain, extra)!;
  const last = values.length - 1;
  const out: [number, number][] = [];
  values.forEach((x, i) => {
    if (typeof x !== "number" || !Number.isFinite(x)) return;
    out.push([Math.round((i / last) * 10000) / 100, sparkY(x, range, h)]);
  });
  return out;
}

/** Visually hidden, read by a screen reader. */
const SR_ONLY: CSSProperties = {
  position: "absolute", width: 1, height: 1, padding: 0, margin: 0, overflow: "hidden", clip: "rect(0, 0, 0, 0)",
  whiteSpace: "nowrap", border: 0,
};

export interface SparklineProps {
  /** The numbers, oldest first; null is a gap. */
  values: readonly (number | null | undefined)[];
  /** The words a screen reader gets instead of the line. Default "Trend over N points, from A to B". */
  summary?: string;
  /** How the default summary writes a number (default the UI language's grouping, at most 2 decimals). */
  format?: (n: number) => string;
  /** The line colour (default the first chart slot). */
  color?: string;
  /** Fill under the line with a light tint of `color`. */
  area?: boolean;
  /** The y range; default the range of the values and the marks. */
  min?: number;
  max?: number;
  /** Horizontal limit lines in a status tone. */
  marks?: readonly SparkMark[];
  width?: number | string;
  height?: number;
  /** Line width in px (default 1.5). */
  strokeWidth?: number;
  testId?: string;
}

/** The limit lines: a status role each, warning dashed and danger solid unless `dashed` says otherwise. */
function SparkMarks({ marks, range, height }: { marks: readonly SparkMark[]; range: [number, number]; height: number }) {
  return (
    <>
      {marks.map((m, i) => {
        const y = sparkY(m.value, range, height);
        return (
          <line key={i} data-kit-spark-mark={m.tone} x1={0} x2={100} y1={y} y2={y} vectorEffect="non-scaling-stroke"
            style={{ stroke: STATUS[m.tone].solid, strokeWidth: 1, strokeDasharray: (m.dashed ?? m.tone === "warning") ? "4 3" : undefined }} />
        );
      })}
    </>
  );
}

/** The words for a screen reader: the caller's summary, else "Trend over N points, from A to B". */
function useSparkWords(values: readonly (number | null | undefined)[], summary?: string, format?: (n: number) => string): string {
  const t = useT(CHART_MESSAGES);
  const lang = useLang();
  if (summary) return summary;
  const nums = sparkNumbers(values);
  const fmt = format ?? ((n: number) => formatNumber(n, lang));
  return t("trend", nums.length, fmt(nums[0]), fmt(nums[nums.length - 1]));
}

export function Sparkline({
  values, summary, format, color = CHART_SERIES[0], area = false, min, max, marks = [], width = "100%", height = 24,
  strokeWidth = 1.5, testId,
}: SparklineProps) {
  const words = useSparkWords(values, summary, format);
  const levels = marks.map((m) => m.value);
  const pts = sparkPoints(values, height, { min, max }, levels);
  const box: CSSProperties = { display: "block", position: "relative", width, height, flexShrink: 0 };
  if (!pts.length) return <span data-kit-sparkline="" data-empty="true" data-testid={testId} style={box} />;
  const line = pts.map(([x, y]) => `${x},${y}`).join(" ");
  return (
    <span data-kit-sparkline="" data-testid={testId} style={box}>
      <svg aria-hidden="true" focusable="false" viewBox={`0 0 100 ${height}`} preserveAspectRatio="none"
        width="100%" height={height} style={{ display: "block", overflow: "visible" }}>
        {area && (
          <polygon points={`${pts[0][0]},${height} ${line} ${pts[pts.length - 1][0]},${height}`}
            style={{ fill: alpha(color, 14), stroke: "none" }} />
        )}
        <SparkMarks marks={marks} range={sparkRange(values, { min, max }, levels)!} height={height} />
        <polyline points={line} vectorEffect="non-scaling-stroke"
          style={{ fill: "none", stroke: color, strokeWidth, strokeLinejoin: "round", strokeLinecap: "round" }} />
      </svg>
      <span style={SR_ONLY}>{words}</span>
    </span>
  );
}
