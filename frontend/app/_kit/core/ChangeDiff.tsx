// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/ChangeDiff.tsx
// AA-1226 (S300 UI/UX audit: audit logs printed field keys, enum keys, ids and ISO strings) — one before / after
// table for every audit view of the ecosystem (Booking audit log and staff activity, CIS audit pages). The words come
// from changeDiff.ts: field labels, enum labels, names of ids, dates and instants in the viewer's zone and language.
// An update lists only the fields that changed, with one line counting the rest; a create or delete lists its fields.
//
// Usage: <ChangeDiff before={row.before} after={row.after} names={names} valueLabel={(f, v) => …} />
// `useDiffFormat()` gives the same formatters to page code (an audit summary through `localizeText`).

import { useMemo } from "react";
import { changeRows, type DiffCell, type DiffFormat, type DiffLabels } from "./changeDiff";
import { CHANGE_DIFF_MESSAGES } from "./changeDiff.messages";
import { formatDay } from "./format";
import { K, TYPE, formatDateTime } from "./tokens";
import { useLang, useT } from "./useI18n";

export type { ChangeRow, DiffCell, DiffFormat, DiffLabels } from "./changeDiff";
export { changeRows, diffValueText, fieldWords, isUuid, localizeText, looksLikeId } from "./changeDiff";

/** The DiffFormat of the current UI language (kit i18n). */
export function useDiffFormat(): DiffFormat {
  const lang = useLang();
  const t = useT(CHANGE_DIFF_MESSAGES);
  return useMemo(
    () => ({
      day: (v: string) => formatDay(v, lang),
      instant: (v: string) => formatDateTime(v, lang),
      yes: t("yes"),
      no: t("no"),
      linked: t("linkedRecord"),
    }),
    [lang, t],
  );
}

export interface ChangeDiffProps extends DiffLabels {
  before: unknown;
  after: unknown;
  /** Fields never shown (ids the page already names, bookkeeping columns). */
  hide?: readonly string[];
  ariaLabel?: string;
  testId?: string;
}

const cellStyle = { padding: "6px 8px", verticalAlign: "top", overflowWrap: "anywhere", wordBreak: "break-word" } as const;

function Cell({ cell, strong }: { cell: DiffCell; strong?: boolean }) {
  return (
    <td title={cell.title} style={{ ...cellStyle, color: strong ? K.ink : K.muted, fontWeight: strong ? 600 : 400 }}>
      {cell.text || "—"}
    </td>
  );
}

export function ChangeDiff({ before, after, hide, ariaLabel, testId, fieldLabels, valueLabel, names }: ChangeDiffProps) {
  const t = useT(CHANGE_DIFF_MESSAGES);
  const fmt = useDiffFormat();
  const { rows, unchanged } = changeRows(before, after, fmt, { fieldLabels, valueLabel, names, hide });
  const head = { ...cellStyle, fontSize: TYPE.caption, fontWeight: 600, letterSpacing: "0.04em", textTransform: "uppercase", color: K.muted, textAlign: "left" } as const;
  return (
    <div data-testid={testId} style={{ borderRadius: 8, background: K.panel, fontSize: TYPE.caption }}>
      {rows.length > 0 ? (
        // Its own horizontal scroll box, like every kit table (the fixed layout wraps long values, so it rarely scrolls).
        <div style={{ overflowX: "auto" }}>
        <table aria-label={ariaLabel ?? t("changes")} style={{ width: "100%", borderCollapse: "collapse", tableLayout: "fixed" }}>
          <colgroup>
            <col style={{ width: "28%" }} />
            <col />
            <col />
          </colgroup>
          <thead>
            <tr>
              <th scope="col" style={head}>{t("field")}</th>
              <th scope="col" style={head}>{t("before")}</th>
              <th scope="col" style={head}>{t("after")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.field} style={{ borderTop: `1px solid ${K.line2}` }}>
                <th scope="row" title={r.field} style={{ ...cellStyle, textAlign: "left", fontWeight: 500, color: K.body }}>
                  {r.label}
                </th>
                <Cell cell={r.before} />
                <Cell cell={r.after} strong={r.changed} />
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      ) : (
        <p style={{ margin: 0, padding: "6px 8px", color: K.muted }}>{t("noChanges")}</p>
      )}
      {unchanged > 0 && (
        <p style={{ margin: 0, padding: "6px 8px", borderTop: `1px solid ${K.line2}`, color: K.muted }}>{t("unchanged", unchanged)}</p>
      )}
    </div>
  );
}
