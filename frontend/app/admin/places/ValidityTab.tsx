"use client";
// app/admin/places/ValidityTab.tsx — AA-1314: the work queue of the Places page (was the Content validity tab of
// page.tsx, AA-847). GET /admin/places/validity, server-side filters and pages. It opens on the findings that block the
// map; the chips above the table carry the report's own counts (the picked country's). Each finding has a reason in
// words and one line that says what to do. Admins (ops.write) fix the not-a-pin and duplicate findings (POST
// /admin/places/validity/fix): dry run first, then apply; every apply writes an audit row and can be undone.
// A failed read is the kit LoadError with Retry; the query key holds the filters, so a late answer to an older filter
// never replaces the current one.

import { useCallback, useMemo, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2 } from "lucide-react";
import {
  apiGet, apiSend, Badge, Button, ChipButton, DataTable, Eyebrow, K, KpiTile, LinkButton, LoadError, LoadingScreen, mono,
  SearchField, Section, Select, SPACE, TYPE, useConfirm, useFormat, useT, WriteOnly,
} from "../../_kit";
import {
  blocksMap, bucketOf, countryOptions, queueChips, reasonOf, validityUrl, type Bucket, type QueueFilters, type Scope, type Summary,
} from "@/lib/placesQueue";
import { useCodeText } from "../_components/useCodeText";
import { PL } from "./messages";
import { PQ, REASON_LABEL, REASON_TODO } from "./queue.messages";

type Item = {
  check: string; reason: string; country: string | null; source_id: string; tour_id: string; title: string | null;
  day: number | null; names: string[]; destination_ids: string[]; detail: string | null; keeper_id: string | null;
  km: number | null; point?: [number, number] | null; hint?: [number, number] | null;
};
type Trend = { build_id: string; built_at: string | null; is_current: boolean; validity: Record<string, number> | null };
type Validity = {
  checks: string[]; reasons: Record<string, string[]>; summary: Summary;
  trend: Trend[]; total: number; page: number; page_size: number; items: Item[];
};
type FixChange = { destination_id: string; name: string; keeper_name?: string; before: object; after: object };
type FixResult = {
  check?: string; findings?: number; changes?: FixChange[]; skipped?: { name: string; why: string }[];
  cross_app_references?: Record<string, number | string>; dry_run: boolean; applied?: number; audit_id?: string;
  restored?: number; fingerprint?: string;
};
type FixBody = Record<string, unknown>;
type Fix = { body: FixBody; result: FixResult };

/** The query key of every read of the Places page: the Refresh button and an applied fix read them again. */
export const PLACES_KEY = "admin-places";

const CHECK_LABEL: Record<string, "checkDuration" | "checkSamePlace" | "checkNotAPin" | "checkDayText" | "checkNotLocated" | "checkPinToCheck"> = {
  duration: "checkDuration", same_place: "checkSamePlace", not_a_pin: "checkNotAPin", day_text: "checkDayText",
  not_located: "checkNotLocated", pin_to_check: "checkPinToCheck",
};
// the fix each reason can take (POST /admin/places/validity/fix `check`)
const FIX_OF: Record<string, string> = {
  area_feature: "not_a_pin", linear_feature: "linear_feature", near_duplicate: "duplicate_place",
};
const START: QueueFilters = { scope: "gate", country: "", check: "", reason: "", q: "", page: 1, pageSize: 50 };
const caption: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted };
const selectStyle: React.CSSProperties = { padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: 8, border: `1px solid ${K.line}`, fontSize: TYPE.small };

function useCheckLabel() {
  const t = useT(PL);
  return useCallback((c: string) => (CHECK_LABEL[c] ? t(CHECK_LABEL[c]) : c), [t]);
}

/** The dry run, apply and undo of a fix, one at a time. */
function useFix(onError: (m: string) => void) {
  const t = useT(PL);
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [fix, setFix] = useState<Fix | null>(null);
  const run = useCallback(async (body: FixBody) => {
    setBusy(true);
    try {
      const result = await apiSend<FixResult>("/api/admin/places/validity/fix", { body });
      setFix({ body, result });
      if (body.dry_run === false) await qc.invalidateQueries({ queryKey: [PLACES_KEY] });
    } catch (e) {
      onError(t("fixFailed", e instanceof Error ? e.message : String(e)));
    } finally { setBusy(false); }
  }, [onError, qc, t]);
  return { busy, fix, run, close: () => setFix(null) };
}

export default function ValidityTab({ countries, onError }: { countries: string[]; onError: (m: string) => void }) {
  const t = useT(PL);
  const q = useT(PQ);
  const [filters, setFilters] = useState<QueueFilters>(START);
  const url = validityUrl(filters);
  const report = useQuery({
    queryKey: [PLACES_KEY, "validity", url], queryFn: () => apiGet<Validity>(url), placeholderData: keepPreviousData,
  });
  const fix = useFix(onError);
  // Every pick starts again on page 1.
  const pick = (patch: Partial<QueueFilters>) => setFilters((f) => ({ ...f, page: 1, ...patch }));
  if (report.isError) {
    return <LoadError what={q("theFindings")} detail={report.error.message} retrying={report.isFetching} onRetry={() => report.refetch()} />;
  }
  if (!report.data) return <LoadingScreen message={t("runningValidity")} />;
  const v = report.data;
  const bucket = bucketOf(v.summary, filters.country);
  return (
    <>
      <QueueBar v={v} bucket={bucket} filters={filters} pick={pick} countries={countryOptions(countries, v.summary, filters.country)}
        busy={fix.busy} onFix={fix.run} />
      {fix.fix && <FixPanel fix={fix.fix} busy={fix.busy} onRun={fix.run} onClose={fix.close} />}
      <Findings v={v} filters={filters} loading={report.isPlaceholderData} busy={fix.busy} onFix={fix.run}
        onPage={(page, pageSize) => pick({ page, pageSize })} />
      <Totals v={v} bucket={bucket} country={filters.country} />
      <Builds trend={v.trend} />
    </>
  );
}

function QueueBar({ v, bucket, filters, pick, countries, busy, onFix }: {
  v: Validity; bucket: Bucket; filters: QueueFilters; pick: (p: Partial<QueueFilters>) => void; countries: string[];
  busy: boolean; onFix: (b: FixBody) => void;
}) {
  const t = useT(PL);
  const q = useT(PQ);
  const label = useCodeText(REASON_LABEL);
  const nameOf = (s: Scope) => (s === "gate" ? q("blocksMap") : s === "all" ? q("allFindings") : label(s.slice("reason:".length)));
  const reason = reasonOf(filters);
  return (
    <Section style={{ marginBottom: SPACE.lg }} bodyStyle={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.md }}>
      <div role="group" aria-label={q("queue")} data-testid="places-queue" style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
        {queueChips(bucket).map((c) => (
          <ChipButton key={c.scope} size="sm" selected={filters.scope === c.scope} onClick={() => pick({ scope: c.scope, check: "", reason: "" })}>
            {q("chip", nameOf(c.scope), c.count)}
          </ChipButton>
        ))}
      </div>
      <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
        <Select aria-label={t("country")} value={filters.country} onChange={(e) => pick({ country: e.target.value })} style={selectStyle}>
          <option value="">{t("allCountries")}</option>
          {countries.map((c) => <option key={c} value={c}>{c}</option>)}
        </Select>
        <FindingSearch onSearch={(term) => pick({ q: term })} />
        {filters.scope === "all" && <CheckSelects v={v} filters={filters} pick={pick} />}
        <span style={{ fontSize: TYPE.small, color: K.muted }}>{t("findings", v.total)}</span>
        {FIX_OF[reason] && (
          <WriteOnly><Button size="sm" disabled={busy}
            onClick={() => onFix({ check: FIX_OF[reason], country: filters.country || null, dry_run: true })}>
            {t("previewFix", [label(reason), filters.country].filter(Boolean).join(", "))}
          </Button></WriteOnly>
        )}
      </div>
    </Section>
  );
}

/** The search of the queue: the server looks through every finding (the kit table's own search sees one page only). */
function FindingSearch({ onSearch }: { onSearch: (term: string) => void }) {
  const q = useT(PQ);
  const [term, setTerm] = useState("");
  return <SearchField value={term} onChange={setTerm} onSearch={onSearch} maxLength={200} aria-label={q("searchFindings")}
    placeholder={q("searchFindings")} size="sm" wrapperStyle={{ flex: "0 1 280px", minWidth: 200 }} />;
}

/** Under "all findings": the Check and Reason filters. */
function CheckSelects({ v, filters, pick }: { v: Validity; filters: QueueFilters; pick: (p: Partial<QueueFilters>) => void }) {
  const t = useT(PL);
  const checkLabel = useCheckLabel();
  const label = useCodeText(REASON_LABEL);
  const reasons = filters.check ? v.reasons[filters.check] ?? [] : Object.values(v.reasons).flat();
  return (
    <>
      <Select aria-label={t("check")} value={filters.check} onChange={(e) => pick({ check: e.target.value, reason: "" })} style={selectStyle}>
        <option value="">{t("allChecks")}</option>
        {v.checks.map((c) => <option key={c} value={c}>{checkLabel(c)}</option>)}
      </Select>
      <Select aria-label={t("reason")} value={filters.reason} onChange={(e) => pick({ reason: e.target.value })} style={selectStyle}>
        <option value="">{t("allReasons")}</option>
        {reasons.map((r) => <option key={r} value={r}>{label(r)}</option>)}
      </Select>
    </>
  );
}

function ReasonCell({ reason }: { reason: string }) {
  const label = useCodeText(REASON_LABEL);
  const todo = useCodeText(REASON_TODO);
  const help = todo(reason);
  return (
    <div style={{ minWidth: 200, maxWidth: 320, whiteSpace: "normal" }}>
      <Badge tone={FIX_OF[reason] ? "warning" : "neutral"}>{label(reason)}</Badge>
      {help !== reason && <div style={{ ...caption, marginTop: SPACE["2xs"] }}>{help}</div>}
    </div>
  );
}

function DetailCell({ it, busy, onFix }: { it: Item; busy: boolean; onFix: (b: FixBody) => void }) {
  const t = useT(PL);
  const q = useT(PQ);
  const text = it.point && it.hint ? q("twoPoints", it.point.join(", "), it.hint.join(", "), it.km ?? 0) : it.detail ?? "";
  return (
    <span style={{ fontSize: TYPE.caption, color: K.body }}>{text}
      {FIX_OF[it.reason] && (
        <WriteOnly><div><LinkButton size="sm" weight="regular" disabled={busy}
          onClick={() => onFix({ check: FIX_OF[it.reason], source_id: it.source_id, country: it.country, dry_run: true })}>
          {t("previewFixTour")}</LinkButton></div></WriteOnly>
      )}
    </span>
  );
}

function Findings({ v, filters, loading, busy, onFix, onPage }: {
  v: Validity; filters: QueueFilters; loading: boolean; busy: boolean; onFix: (b: FixBody) => void;
  onPage: (page: number, pageSize: number) => void;
}) {
  const t = useT(PL);
  const q = useT(PQ);
  const checkLabel = useCheckLabel();
  const columns = useMemo<ColumnDef<Item, unknown>[]>(() => [
    { id: "tour", header: t("tour"), accessorFn: (it) => it.title ?? it.tour_id,
      cell: ({ row }) => <>{row.original.title ?? row.original.tour_id}
        <div style={{ ...caption, fontFamily: mono }}>{row.original.source_id.slice(0, 8)}</div></> },
    { accessorKey: "country", header: t("country"), cell: ({ row }) => row.original.country ?? "—" },
    { accessorKey: "reason", header: t("reason"), cell: ({ row }) => <ReasonCell reason={row.original.reason} /> },
    { id: "places", header: t("places"), accessorFn: (it) => it.names.join(" · "),
      cell: ({ row }) => <>{row.original.names.join(" · ") || "—"}
        {row.original.km != null && <span style={{ color: K.muted }}> ({row.original.km} km)</span>}</> },
    { accessorKey: "day", header: t("day"), meta: { align: "right" }, cell: ({ row }) => row.original.day ?? "—" },
    { accessorKey: "check", header: t("check"), cell: ({ row }) => checkLabel(row.original.check) },
    { id: "detail", header: t("detail"), accessorFn: (it) => it.detail ?? "",
      cell: ({ row }) => <DetailCell it={row.original} busy={busy} onFix={onFix} /> },
  ], [busy, checkLabel, onFix, t]);
  const empty = filters.q.trim() ? { title: q("noMatch"), text: q("noMatchDesc") }
    : blocksMap(filters.scope, v.summary.catalog) ? { title: q("nothingBlocks"), text: q("nothingBlocksDesc") }
      : { title: t("noFindings"), text: t("noFindingsDesc") };
  return (
    <DataTable<Item> tableId="admin-places-validity" data={v.items} columns={columns} loading={loading}
      getRowId={(it) => `${it.source_id}-${it.check}-${it.reason}-${it.day ?? ""}-${it.names.join("|")}`}
      serverPagination={{ pageIndex: v.page - 1, pageSize: v.page_size, total: v.total,
        onChange: (pi, ps) => onPage(ps !== filters.pageSize ? 1 : pi + 1, ps) }}
      enableCsv csvFilename="places-validity.csv"
      searchable={false} emptyTitle={empty.title} emptyDescription={empty.text} />
  );
}

function Totals({ v, bucket, country }: { v: Validity; bucket: Bucket; country: string }) {
  const t = useT(PL);
  const checkLabel = useCheckLabel();
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: SPACE.md, marginTop: SPACE.lg }}>
      <KpiTile label={t("toursFlagged")} value={`${bucket.tours_flagged}/${bucket.tours}`} icon={<AlertTriangle size={16} />}
        hintTone={bucket.tours_flagged ? "warning" : "success"} hint={country || t("wholeCatalog")} />
      {bucket.gate && (
        <KpiTile label={t("flipGate")} value={bucket.gate.pass ? t("pass") : t("blocking", bucket.gate.items)}
          icon={bucket.gate.pass ? <CheckCircle2 size={16} /> : <AlertTriangle size={16} />}
          hintTone={bucket.gate.pass ? "success" : "warning"} hint={t("toursN", bucket.gate.tours)} />
      )}
      {v.checks.map((ch) => (
        <KpiTile key={ch} label={checkLabel(ch)} value={String(bucket.checks[ch]?.items ?? 0)}
          hint={t("toursN", bucket.checks[ch]?.tours ?? 0)} />
      ))}
    </div>
  );
}

function Builds({ trend }: { trend: Trend[] }) {
  const t = useT(PL);
  const { formatDateTime } = useFormat();
  if (!trend.length) return null;
  return (
    <Section style={{ marginTop: SPACE.lg }}>
      <Eyebrow>{t("lastBuilds")}</Eyebrow>
      {trend.map((b) => (
        <div key={b.build_id} style={{ fontSize: TYPE.small, color: K.body, fontFamily: mono }}>
          {formatDateTime(b.built_at)} {b.is_current ? t("current") : ""} ·{" "}
          {b.validity ? t("flaggedOf", String(b.validity.tours_flagged ?? "?"), String(b.validity.tours ?? "?")) : t("noValidity")}
        </div>
      ))}
    </Section>
  );
}

function FixPanel({ fix, busy, onRun, onClose }: {
  fix: Fix; busy: boolean; onRun: (b: FixBody) => void; onClose: () => void;
}) {
  const t = useT(PL);
  const r = fix.result;
  const refs = Object.entries(r.cross_app_references ?? {});
  return (
    <Section style={{ marginBottom: SPACE.lg }}>
      <Eyebrow>{r.dry_run ? t("dryRun") : t("applied")} — {r.check ?? t("undo")}</Eyebrow>
      <FixSummary r={r} />
      {(r.changes ?? []).slice(0, 20).map((c) => (
        <div key={c.destination_id} style={{ fontSize: TYPE.small, fontFamily: mono, color: K.body }}>
          {c.name}{c.keeper_name ? ` → ${c.keeper_name}` : ""}: {JSON.stringify(c.before)} → {JSON.stringify(c.after)}
        </div>
      ))}
      {refs.length > 0 && (
        <div style={{ ...caption, marginTop: SPACE.sm }}>{t("otherApps")}{" "}{refs.map(([k, n]) => `${k}: ${n}`).join(" · ")}</div>
      )}
      <FixActions fix={fix} busy={busy} onRun={onRun} onClose={onClose} />
    </Section>
  );
}

function FixSummary({ r }: { r: FixResult }) {
  const t = useT(PL);
  return (
    <div style={{ fontSize: TYPE.small, color: K.body, marginBottom: SPACE.sm }}>
      {r.restored !== undefined ? t("rowsRestored", r.restored, r.dry_run) : t("placesChanged", r.changes?.length ?? 0, r.dry_run)}
      {r.audit_id && <> · {t("audit")} <span style={{ fontFamily: mono }}>{r.audit_id.slice(0, 8)}</span></>}
      {!!r.skipped?.length && t("skipped", r.skipped.length)}
    </div>
  );
}

/** Apply a dry run (after a confirm), undo an applied fix, close. */
function FixActions({ fix, busy, onRun, onClose }: {
  fix: Fix; busy: boolean; onRun: (b: FixBody) => void; onClose: () => void;
}) {
  const t = useT(PL);
  const { confirm, confirmDialog } = useConfirm();   // AA-1217: the kit ConfirmModal, not the browser's confirm()
  const r = fix.result;
  const writes = (r.changes?.length ?? 0) > 0 || (r.restored ?? 0) > 0;
  const undoable = !r.dry_run && r.audit_id && r.restored === undefined;
  const apply = async () => {
    const ok = await confirm({ title: t("confirmFix"), consequence: t("fixConsequence"), confirmLabel: t("apply") });
    if (ok) onRun({ ...fix.body, dry_run: false, fingerprint: r.fingerprint });
  };
  return (
    <div style={{ display: "flex", gap: SPACE.sm, marginTop: SPACE.sm }}>
      {confirmDialog}
      {r.dry_run && writes && <Button variant="primary" size="sm" disabled={busy} onClick={apply}>{t("apply")}</Button>}
      {undoable && <Button size="sm" disabled={busy} onClick={() => onRun({ undo: r.audit_id, dry_run: true })}>{t("undoEllipsis")}</Button>}
      <Button size="sm" onClick={onClose}>{t("close")}</Button>
    </div>
  );
}
