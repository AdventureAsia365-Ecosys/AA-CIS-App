"use client";
// app/admin/upload/DuplicateReview.tsx — the last step of the import: one decision per row that looks like a tour already
// in CIS (moved out of page.tsx, AA-1307; the decisions and their rules: stagingDecisions.ts, MatchNote.tsx,
// MergePanel.tsx). AA-1488: no decision is preselected; a row nobody decided stays and can be opened again (WaitingReview).
// AA-1491: a table (ReviewTable.tsx) with one decision for many rows (BulkBar.tsx); every row keeps its own result.

import { ArrowRight } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, Callout, Eyebrow, K, SPACE, Section, Spinner, TYPE, useT, useToast } from "../../_kit";
import { LoadError } from "../../_kit/core/LoadError";
import { DR } from "./DuplicateReview.messages";
import type { MergeChoice } from "./MergePanel";
import { UP } from "./messages";
import { ReviewTable } from "./ReviewTable";
import { readStaged } from "./sendDecision";
import { canConfirm, decidedRows, type Decision, type StagingItem } from "./stagingDecisions";
import { useDecisions, type Order } from "./useDecisions";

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
  const d = useT(DR);
  const toast = useToast();
  const [decisions, setDecisions] = useState<Record<string, Decision | undefined>>({});   // none: it stays here
  const [merges, setMerges] = useState<Record<string, MergeChoice>>({});
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState("");
  const { results, submitted, progress, send } = useDecisions(onTour);
  const submitting = progress !== null;
  const decided = decidedRows(items, decisions, submitted);
  const left = items.filter((i) => !submitted[i.staging_id]).length;

  async function run(orders: Order[]) {
    setError("");
    const failed = await send(orders);
    setSelected(failed);        // the rows to look at again
    if (failed.length) {
      setError(d("summary", orders.length - failed.length, failed.length));
      return;
    }
    const waiting = left - orders.length;
    toast.success(waiting ? t("someWait", waiting) : t("allApplied"));
    if (!waiting) onDone(0);
  }

  const confirmAll = () => run(decided.map((item) => ({
    item, decision: decisions[item.staging_id] as Decision, merge: merges[item.staging_id],
  })));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg }}>
      <Section>
        <Eyebrow>{t("dupTitle", items.length)}</Eyebrow>
        <p style={{ fontSize: TYPE.caption, color: K.muted, margin: `0 0 ${SPACE.md}` }}>{t("dupIntro")} {d("selectHint")}</p>
        {error && <Callout tone="danger" role="alert" style={{ marginBottom: SPACE.md }}>{error}</Callout>}
        {progress && (
          <div role="status" style={{ display: "flex", alignItems: "center", gap: SPACE.sm, marginBottom: SPACE.md, fontSize: TYPE.small }}>
            <Spinner size={13} /> {d("working", progress.done, progress.all)}
          </div>
        )}
        <ReviewTable items={items} decisions={decisions} merges={merges} results={results} submitted={submitted}
          disabled={submitting || locked} selected={selected} onSelected={setSelected}
          onDecision={(id, value) => setDecisions((prev) => ({ ...prev, [id]: value }))}
          onMerge={(id, choice) => setMerges((prev) => ({ ...prev, [id]: choice }))}
          onBulk={(rows, decision, reason) => void run(rows.map((item) => ({ item, decision, reason })))} />
      </Section>
      <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.md }}>
        <Button variant="secondary" disabled={submitting} onClick={() => onDone(left)}>{t("skipLater")}</Button>
        <Button variant="primary" disabled={!canConfirm(submitting || locked, items, decisions, merges, submitted)}
          onClick={() => void confirmAll()}>
          {submitting ? <><Spinner size={13} /> {t("saving")}</> : <>{t("confirmDecisions", decided.length)} <ArrowRight size={14} /></>}
        </Button>
      </div>
    </div>
  );
}
