// app/_kit/chart.ts
// CIS-local chart styling for recharts (moved from the legacy admin/_components/adminUi.tsx, AA-994 S6b). The chart
// colours themselves come from `useChartColors` (app/_kit/useTheme.ts).

import { K, TYPE } from "./core/tokens";

/** Recharts `<Tooltip {...CHART_TOOLTIP} />`: a fixed-dark panel in both themes (a tooltip floats over the chart),
 *  on-dark text. */
export const CHART_TOOLTIP = {
  contentStyle: {
    background: K.surfaceInverse, border: `1px solid ${K.sidePanel}`,
    borderRadius: 8, fontSize: TYPE.caption, color: K.onDark,
  },
  labelStyle: { color: K.onDark },
};
