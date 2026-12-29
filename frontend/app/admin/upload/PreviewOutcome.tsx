"use client";
// app/admin/upload/PreviewOutcome.tsx — AA-1415: the outcome of an uploaded file in the Upload preview. Rows that are
// saved with an empty field, rows held for Duplicate Review and rows skipped are counted and listed apart, so
// "skipped" only counts rows that are not saved.

import React from "react";
import { Badge, DataTable, Eyebrow, K, SPACE, Section, TYPE, sans, space, useT, type Translator } from "../../_kit";
import { PO } from "./PreviewOutcome.messages";
import { outcomeLists, previewTotals, rowPlace, type OutcomeKind, type PreviewResult, type PreviewRow } from "./uploadOutcome";

type Tone = "success" | "warning" | "info" | "danger";
const TONE: Record<OutcomeKind, Tone> = { warnings: "warning", review: "info", blocked: "danger" };
const COLOR: Record<OutcomeKind, string> = { warnings: K.amberDeep, review: K.muted, blocked: K.danger };

/** The counts of every file of the upload together. */
export function PreviewCards({ results, files }: { results: (PreviewResult | undefined)[]; files: number }) {
  const t = useT(PO);
  const n = previewTotals(results);
  const cards = [
    { label: t("cardReady"), value: n.ready, note: n.warnings ? t("warningsN", n.warnings) : null, color: K.success },
    { label: t("cardReview"), value: n.review, note: null, color: n.review ? K.accentDeep : K.muted2 },
    { label: t("cardBlocked"), value: n.blocked, note: null, color: n.blocked ? K.danger : K.muted2 },
    { label: t("cardFiles"), value: files, note: null, color: K.accentDeep },
  ];
  return (
    <div data-testid="upload-preview-cards" style={{ display: "grid", gap: SPACE.md,
      gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 160px), 1fr))" }}>
      {cards.map((c) => (
        <Section key={c.label}>
          <Eyebrow>{c.label}</Eyebrow>
          <div style={{ fontFamily: sans, fontVariantNumeric: "tabular-nums", fontSize: TYPE.metric, fontWeight: 600,
            color: c.color, letterSpacing: "-0.02em" }}>{c.value}</div>
          {c.note && <div style={{ fontSize: TYPE.caption, color: K.amberDeep }}>{c.note}</div>}
        </Section>
      ))}
    </div>
  );
}

/** The counts of one file, in its header. */
export function PreviewBadges({ result }: { result: PreviewResult | undefined }) {
  const t = useT(PO);
  const n = previewTotals([result]);
  return (
    <span style={{ display: "inline-flex", gap: SPACE.xs, flexWrap: "wrap" }}>
      <Badge tone="success">{t("readyN", n.ready)}</Badge>
      {n.warnings > 0 && <Badge tone="warning">{t("warningsN", n.warnings)}</Badge>}
      {n.review > 0 && <Badge tone="info">{t("reviewN", n.review)}</Badge>}
      {n.blocked > 0 && <Badge tone="danger">{t("blockedN", n.blocked)}</Badge>}
    </span>
  );
}

/** A word of the message table by a key built from an API code; the code itself when the table lacks it. */
function word(t: Translator<typeof PO.en>, key: string, code: string): string {
  return key in PO.en ? String(t(key as "r_missing_fields")) : code;
}

function details(t: Translator<typeof PO.en>, row: PreviewRow): string {
  if (row.missing_fields?.length) return row.missing_fields.map((f) => word(t, `f_${f}`, f)).join(", ");
  return row.message ?? "";
}

/** The rows of one file that need a look, one table per outcome. */
export function PreviewOutcome({ result }: { result: PreviewResult | undefined }) {
  const t = useT(PO);
  return (
    <>
      {outcomeLists(result).map(({ kind, rows }) => (
        <div key={kind} data-testid={`upload-outcome-${kind}`}>
          <div style={{ padding: `${SPACE.sm} ${space(5)} 0`, fontSize: TYPE.caption, fontWeight: 700,
            textTransform: "uppercase", letterSpacing: "0.12em", color: COLOR[kind] }}>
            {t(`title_${kind}`)} ({rows.length})
          </div>
          <div style={{ padding: `${SPACE.xs} ${space(5)} 0`, fontSize: TYPE.caption, color: K.muted }}>{t(`intro_${kind}`)}</div>
          <div data-testid="upload-table-inset" style={{ padding: `${SPACE.sm} ${space(5)} ${SPACE.lg}`, minWidth: 0 }}>
            <DataTable<PreviewRow & { rowId: string }>
              tableId={`upload-parsed-${kind}`}
              data={rows.map((r, i) => ({ ...r, rowId: String(i) }))}
              getRowId={(r) => r.rowId}
              searchable={false}
              paginate={false}
              compact
              columns={[
                { id: "name", header: t("colTour"), enableSorting: false,
                  cell: ({ row: { original: r } }) => <span style={{ fontWeight: 600 }}>{r.src_name}</span> },
                { id: "country", header: t("colCountry"), enableSorting: false,
                  cell: ({ row: { original: r } }) => r.country || "—" },
                { id: "place", header: t("colPlace"), enableSorting: false,
                  cell: ({ row: { original: r } }) => rowPlace(r, (n) => t("rowN", n)) || "—" },
                { id: "reason", header: t("colReason"), enableSorting: false,
                  cell: ({ row: { original: r } }) => <Badge tone={TONE[kind]}>{word(t, `r_${r.reason}`, r.reason)}</Badge> },
                { id: "details", header: t("colDetails"), enableSorting: false,
                  cell: ({ row: { original: r } }) => (
                    <span style={{ fontSize: TYPE.caption, color: K.muted }}>{details(t, r)}</span>) },
              ]}
            />
          </div>
        </div>
      ))}
    </>
  );
}
