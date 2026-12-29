"use client";
// app/admin/upload/DuplicateReview.tsx — the last step of the import: one decision per row that looks like a tour already
// in CIS (moved out of page.tsx, AA-1307; the decisions and their rules: stagingDecisions.ts, MatchNote.tsx,
// MergePanel.tsx). AA-1488: no decision is preselected; a row nobody decided stays and can be opened again (WaitingReview).

import { ArrowRight } from "lucide-react";
import { useEffect, useState } from "react";
import {
  Badge, Button, Callout, DateText, Eyebrow, K, SPACE, Section, Select, Spinner, TYPE, sans, space, useT, useToast,
} from "../../_kit";
import { LoadError } from "../../_kit/core/LoadError";
import { MatchNote } from "./MatchNote";
import { MergeSlot, type MergeChoice } from "./MergePanel";
import { UP } from "./messages";
import { readStaged, sendDecision } from "./sendDecision";
import { bringsTour, canConfirm, decidedRows, decisionLabels, type Decision, type StagingItem } from "./stagingDecisions";

const SUMMARY_CHARS = 200;
const shorten = (s: string | null | undefined) => (s && s.length > SUMMARY_CHARS ? `${s.slice(0, SUMMARY_CHARS)}…` : s);

function Side({ title, tone, fields, divider }: {
  title: string; tone: string; fields: [string, React.ReactNode][]; divider?: boolean;
}) {
  return (
    <div style={{ padding: `${SPACE.md} ${SPACE.lg}`, borderRight: divider ? `1px solid ${K.line}` : undefined, minWidth: 0,
      overflowWrap: "anywhere" }}>
      <div style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.12em", color: tone,
        marginBottom: SPACE.sm }}>{title}</div>
      {fields.filter(([, value]) => value).map(([label, value]) => (
        <div key={label} style={{ marginBottom: SPACE.xs }}>
          <div style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em",
            color: K.muted, marginBottom: SPACE["2xs"] }}>{label}</div>
          <div style={{ fontSize: TYPE.caption, color: K.body }}>{value}</div>
        </div>
      ))}
    </div>
  );
}

function StagedRow({ item, decision, done, onDecision, onMerge }: {
  item: StagingItem; decision: Decision | undefined; done: boolean;
  onDecision: (d: Decision | undefined) => void; onMerge: (c: MergeChoice) => void;
}) {
  const t = useT(UP);
  const { incoming, existing } = item;
  const name = incoming.src_name || "—";
  return (
    <div style={{ border: `1px solid ${done ? K.success : K.line}`, borderRadius: 10, overflow: "hidden" }}>
      <div style={{ padding: `${SPACE.sm} ${SPACE.lg}`, background: K.bg, borderBottom: `1px solid ${K.line}`,
        display: "flex", alignItems: "center", justifyContent: "space-between", gap: SPACE.sm }}>
        <span style={{ fontWeight: 600, fontSize: TYPE.small, color: K.ink, minWidth: 0, overflowWrap: "anywhere" }}>{name}</span>
        {done && <Badge tone="success">{t("done")}</Badge>}
      </div>
      <MatchNote item={item} />
      <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))" }}>
        <Side divider title={t("incoming")} tone={K.accentDeep} fields={[
          [t("lName"), incoming.src_name], [t("lCountry"), incoming.country], [t("lPrice"), incoming.price_raw],
          [t("lProvider"), incoming.provider], [t("lSummary"), shorten(incoming.src_summary)],
        ]} />
        <Side title={t("existing")} tone={K.muted} fields={[
          [t("lName"), existing.src_name], [t("lCountry"), existing.country], [t("lPrice"), existing.price_raw],
          [t("lProvider"), existing.provider],
          [t("lIngested"), existing.ingest_at ? <DateText value={existing.ingest_at} relative /> : null],
          [t("lSummary"), shorten(existing.src_summary)],
        ]} />
      </div>
      {!done && (
        <div style={{ padding: `${SPACE.sm} ${SPACE.lg}`, borderTop: `1px solid ${K.line}`,
          display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.md }}>
          <span aria-hidden style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.muted, flexShrink: 0 }}>{t("decision")}</span>
          <Select
            aria-label={t("decisionFor", name)}
            value={decision ?? ""}
            onChange={(e) => onDecision((e.target.value || undefined) as Decision | undefined)}
            style={{ padding: `${SPACE.xs} ${SPACE.sm}`, borderRadius: 6, border: `1px solid ${K.line}`, fontSize: TYPE.caption,
              fontFamily: sans, background: K.card, flex: "1 1 200px", minWidth: 0 }}
          >
            <option value="">{t("decLater")}</option>
            {Object.entries(decisionLabels(item)).map(([val, label]) => <option key={val} value={val}>{t(label)}</option>)}
          </Select>
        </div>
      )}
      <MergeSlot stagingId={item.staging_id} open={decision === "merge"} done={done} onChange={onMerge} />
    </div>
  );
}

/** The staged rows of the imports. The rows already read stay on screen while a longer list is read (a retried file can
 * stage more rows), with the imports they belong to; a failed read is an error with a retry, never "no duplicates". */
function useStaged(batchIds: string[]) {
  const [loaded, setLoaded] = useState<{ key: string; items: StagingItem[] } | null>(null);
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const key = batchIds.join(",");
  useEffect(() => {
    let alive = true;
    readStaged(key.split(","))
      .then((items) => { if (alive) { setLoaded({ key, items }); setFailedKey(null); } })
      .catch(() => { if (alive) setFailedKey(key); });
    return () => { alive = false; };
  }, [key, attempt]);
  return {
    items: loaded?.items ?? null, loadedIds: loaded?.key.split(",") ?? [], upToDate: loaded?.key === key,
    failed: failedKey === key, retry: () => { setFailedKey(null); setAttempt((n) => n + 1); },
  };
}

/** `busy`: a file is still uploading, read or saved, so more rows may come. The list stays mounted then (the picks are
 * kept, by staging_id) and Confirm waits. Closing names the imports that were on screen, never one still being read. */
export function DuplicateReview({ batchIds, busy, onDone, onTour }: {
  batchIds: string[]; busy: boolean; onDone: (batchIds: string[], waiting: number) => void; onTour: () => void;
}) {
  const t = useT(UP);
  const { items, loadedIds, upToDate, failed, retry } = useStaged(batchIds);
  if (!items) {
    return failed ? <LoadError message={t("dupsLoadFailed")} onRetry={retry} /> : (
      <Section>
        <div role="status" style={{ display: "flex", alignItems: "center", gap: SPACE.sm, color: K.muted, fontSize: TYPE.small }}>
          <Spinner size={16} /> {t("loadingDups")}
        </div>
      </Section>
    );
  }
  return (
    <>
      {failed && <LoadError message={t("dupsLoadFailed")} onRetry={retry} />}
      {items.length === 0
        ? <Callout tone="success" title={t("noDups")}
            actions={<Button size="sm" onClick={() => onDone(loadedIds, 0)}>{t("seeResult")}</Button>} />
        : <Decisions items={items} locked={busy || !upToDate} onTour={onTour}
            onDone={(waiting) => onDone(loadedIds, waiting)} />}
    </>
  );
}

function Decisions({ items, locked, onDone, onTour }: {
  items: StagingItem[]; locked: boolean; onDone: (waiting: number) => void; onTour: () => void;
}) {
  const t = useT(UP);
  const toast = useToast();
  const [decisions, setDecisions] = useState<Record<string, Decision | undefined>>({});   // none: it stays here
  const [merges, setMerges] = useState<Record<string, MergeChoice>>({});
  const [submitted, setSubmitted] = useState<Record<string, boolean>>({});
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const decided = decidedRows(items, decisions, submitted);
  const left = items.filter((i) => !submitted[i.staging_id]).length;

  async function confirmAll() {
    setSubmitting(true);
    setError("");
    const results: Record<string, boolean> = {};
    const failures: string[] = [];
    for (const item of decided) {
      const decision = decisions[item.staging_id] as Decision;
      const sent = await sendDecision(item, decision, merges[item.staging_id], t("handMadeMatch"));
      if (sent.ok && bringsTour(decision)) onTour();
      results[item.staging_id] = sent.ok;
      if (sent.notice) toast.info(sent.notice, 0);
      if (sent.failure) failures.push(sent.failure);
    }
    setSubmitted((prev) => ({ ...prev, ...results }));
    setSubmitting(false);
    if (Object.values(results).every(Boolean)) {
      const waiting = left - decided.length;
      toast.success(waiting ? t("someWait", waiting) : t("allApplied"));
      if (!waiting) onDone(0);
    } else {
      setError(failures.length ? t("someFailedList", failures.join("; ")) : t("someFailed"));
    }
  }

  function skip() {
    setError("");
    onDone(left);
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg }}>
      <Section>
        <Eyebrow>{t("dupTitle", items.length)}</Eyebrow>
        <p style={{ fontSize: TYPE.caption, color: K.muted, margin: `0 0 ${SPACE.lg}` }}>{t("dupIntro")}</p>
        {error && <Callout tone="danger" role="alert" style={{ marginBottom: SPACE.md }}>{error}</Callout>}
        <div style={{ display: "flex", flexDirection: "column", gap: space(5) }}>
          {items.map((item) => (
            <StagedRow key={item.staging_id} item={item} decision={decisions[item.staging_id]} done={!!submitted[item.staging_id]}
              onDecision={(d) => setDecisions((prev) => ({ ...prev, [item.staging_id]: d }))}
              onMerge={(c) => setMerges((prev) => ({ ...prev, [item.staging_id]: c }))} />
          ))}
        </div>
      </Section>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.md }}>
        <Button variant="secondary" disabled={submitting} onClick={skip}>{t("skipLater")}</Button>
        <Button variant="primary" disabled={!canConfirm(submitting || locked, items, decisions, merges, submitted)} onClick={confirmAll}>
          {submitting ? <><Spinner size={13} /> {t("saving")}</> : <>{t("confirmDecisions", decided.length)} <ArrowRight size={14} /></>}
        </Button>
      </div>
    </div>
  );
}
