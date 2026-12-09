// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
// app/_kit/core/chart.ts
// AA-1232 (S300 UI audit 6.6, P1-09) — the chart tokens and the chart chrome of every app, read from tokens.css:
//
//   CHART_SERIES  the eight categorical slots (--aa-chart-1 to -8), validated in both themes: 3:1 or more on the card
//                 and the page canvas, adjacent slots apart for colour-vision deficiency (lib/tokensContrast.test.mjs).
//                 Take them in order (seriesColor(i)) and never reorder: the order is what keeps neighbours apart. A
//                 chart that compares every pair of series (scatter, map, small multiples) uses CHART_PAIRS_MAX slots;
//                 from a ninth series on, fold the rest into "Other" (seriesColor wraps, which repeats a colour).
//   CHART         the chrome: gridline, axis line, tick / legend label, tooltip ground and text.
//   CHART_TOOLTIP the Recharts tooltip props (a dark panel in both themes; moved from the CIS-local app/_kit/chart.ts).
//
// Status in a chart (a warning or critical limit, an error count) uses the STATUS roles of tokens.ts (warning.solid,
// danger.solid) with a label, never a series slot; text never takes a series colour.
//
// Recharts draws `stroke` / `fill` as SVG attributes, so a page resolves these with the app's useChartColors()
// (core/useTheme.ts), which accepts "var(--x)" as well as "--x". The kit Sparkline draws with CSS and needs no
// resolving.

import { K, TYPE } from "./tokens";

/** The eight categorical series colours, in their fixed order (slot 1 first). */
export const CHART_SERIES = [
  "var(--aa-chart-1)", "var(--aa-chart-2)", "var(--aa-chart-3)", "var(--aa-chart-4)",
  "var(--aa-chart-5)", "var(--aa-chart-6)", "var(--aa-chart-7)", "var(--aa-chart-8)",
] as const;

/** The most series a chart that compares every pair (scatter, map) may colour apart: slots 1 to 3. */
export const CHART_PAIRS_MAX = 3;

/** The colour of the i-th series (0-based), in slot order; it wraps after the eighth (fold the rest into "Other"). */
export function seriesColor(i: number): string {
  const n = CHART_SERIES.length;
  return CHART_SERIES[((Math.trunc(i) % n) + n) % n];
}

/** The chart chrome: gridlines, the axis line, tick and legend labels, the tooltip panel and its text. */
export const CHART = {
  grid: "var(--aa-chart-grid)",
  axis: "var(--aa-chart-axis)",
  label: "var(--aa-chart-label)",
  tooltipBg: "var(--aa-chart-tooltip-bg)",
  tooltipFg: "var(--aa-chart-tooltip-fg)",
} as const;

/** The font size of tick and legend labels. */
export const CHART_LABEL_SIZE = TYPE.caption;

/** Recharts `<Tooltip {...CHART_TOOLTIP} />`: a dark panel in both themes (a tooltip floats over the chart), light
 *  text. CSS, so the var() values need no resolving. */
export const CHART_TOOLTIP = {
  contentStyle: {
    background: CHART.tooltipBg, border: `1px solid ${K.sidePanel}`,
    borderRadius: 8, fontSize: TYPE.caption, color: CHART.tooltipFg,
  },
  labelStyle: { color: CHART.tooltipFg },
  itemStyle: { color: CHART.tooltipFg },
};
