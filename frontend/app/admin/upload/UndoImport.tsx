"use client";
// app/admin/upload/UndoImport.tsx — AA-1494: undo of one import. It counts first (undo-preview), names the tours that stay
// with the reason, and sends the count the person saw: when the import changed meanwhile the server refuses and the list
// is read again.

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  ApiError, Button, Callout, DataTable, Drawer, K, SPACE, TYPE, apiGet, apiSend, useT, useToast, type ColumnDef, type Translator,
} from "../../_kit";
import { LoadError } from "../../_kit/core/LoadError";
import { uploadFileName } from "@/lib/uploadFileName";
import { IH } from "./ImportHistory.messages";
import { oldVersionHref, undoDoes, undoPreviewUrl, undoUrl, type ImportRow, type KeptTour, type UndoPreview, type UndoResult } from "./importHistory";

type T = Translator<(typeof IH)["en"]>;
const text = { fontSize: TYPE.small, color: K.body, margin: 0 } as const;

function keptColumns(t: T): ColumnDef<KeptTour, unknown>[] {
  return [
    { id: "tour", header: t("colTour"), accessorFn: (k) => k.src_name.toLowerCase(), cell: ({ row: { original: k } }) => (
      <span style={{ overflowWrap: "anywhere" }}>{k.src_name}{k.sku ? <span style={{ color: K.muted }}> · {k.sku}</span> : null}</span>) },
    { id: "row", header: t("colRow"), accessorFn: (k) => `${k.source_tab ?? ""} ${String(k.source_row_from ?? 0).padStart(6, "0")}`,
      meta: { priority: 2 }, cell: ({ row: { original: k } }) => [k.source_tab, k.source_row_from].filter(Boolean).join(", ") || "—" },
    { id: "reason", header: t("colReason"), accessorFn: (k) => t(`why_${k.reason}`), meta: { priority: 1 },
      cell: ({ row: { original: k } }) => {
        const href = oldVersionHref(k);
        return <span>{t(`why_${k.reason}`)}{href && <><br /><a href={href} style={{ color: K.accentDeep, textDecoration: "underline" }}>{t("oldVersion")}</a></>}</span>;
      } },
  ];
}

function Kept({ kept }: { kept: KeptTour[] }) {
  const t = useT(IH);
  if (kept.length === 0) return null;
  return (
    <section data-testid="undo-kept" style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      <h3 style={{ margin: 0, fontSize: TYPE.body, color: K.ink }}>{t("keptTitle", kept.length)}</h3>
      <p style={{ ...text, color: K.muted }}>{t("keptNote")}</p>
      {kept.some((k) => oldVersionHref(k)) && <Callout tone="info">{t("replacedNote")}</Callout>}
      <DataTable<KeptTour> tableId="undo-kept" data={kept} getRowId={(k) => k.tour_id} searchable={false} compact
        caption={t("keptTitle", kept.length)} columns={keptColumns(t)} />
    </section>
  );
}

function Plan({ plan }: { plan: UndoPreview }) {
  const t = useT(IH);
  return (
    <>
      <Callout tone={plan.remove > 0 ? "warning" : "info"} testId="undo-count">
        {plan.remove > 0 ? t("willRemove", plan.remove) : t("nothing")}{plan.waiting > 0 ? ` ${t("willDrop", plan.waiting)}` : ""}
      </Callout>
      {undoDoes(plan) && <p style={text}>{t("after")}</p>}
      <Kept kept={plan.kept} />
    </>
  );
}

/** The count, the refusal of the server and the undo itself. */
function useUndo(batch: string, onUndone: () => void) {
  const t = useT(IH);
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const plan = useQuery({ queryKey: ["import-undo", batch], queryFn: () => apiGet<UndoPreview>(undoPreviewUrl(batch)),
    gcTime: 0, staleTime: 0, retry: false });

  async function undo(remove: number) {
    setBusy(true);
    setRefused(null);
    try {
      const done = await apiSend<UndoResult>(undoUrl(batch), { body: { remove } });
      toast.success(t("done", done.removed));
      onUndone();
    } catch (e) {
      setRefused(e instanceof ApiError ? e.message : t("failed"));
      void plan.refetch();
    } finally {
      setBusy(false);
    }
  }
  return { plan, ready: plan.data && !plan.isFetching ? plan.data : null, busy, refused, undo };
}

function Footer({ ready, busy, onClose, onUndo }: { ready: UndoPreview | null; busy: boolean; onClose: () => void;
  onUndo: (remove: number) => void }) {
  const t = useT(IH);
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, justifyContent: "flex-end" }}>
      <Button variant="secondary" onClick={onClose} disabled={busy}>{t("cancel")}</Button>
      {ready && undoDoes(ready) && (
        <Button variant="danger" disabled={busy} onClick={() => onUndo(ready.remove)}>
          {ready.remove > 0 ? t("confirm", ready.remove) : t("confirmRows")}
        </Button>
      )}
    </div>
  );
}

function PlanBody({ plan, ready }: Pick<ReturnType<typeof useUndo>, "plan" | "ready">) {
  const t = useT(IH);
  if (plan.isError) {
    return <LoadError message={plan.error instanceof ApiError ? plan.error.message : t("failed")} onRetry={() => void plan.refetch()} />;
  }
  return ready ? <Plan plan={ready} /> : <p role="status" style={text}>{t("loading")}</p>;
}

export function UndoImport({ row, onClose, onUndone }: { row: ImportRow; onClose: () => void; onUndone: () => void }) {
  const t = useT(IH);
  const { plan, ready, busy, refused, undo } = useUndo(row.batch_id ?? "", onUndone);
  return (
    <Drawer open onClose={onClose} width={720} title={t("title")} testId="undo-import"
      footer={<Footer ready={ready} busy={busy} onClose={onClose} onUndo={(n) => void undo(n)} />}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
        <p style={{ ...text, fontWeight: 600, overflowWrap: "anywhere" }}>
          {uploadFileName(row.filename)}{row.tabs?.length ? ` · ${t("tabs", row.tabs.join(", "))}` : ""}
        </p>
        {refused && <Callout tone="danger" role="alert">{refused}</Callout>}
        <PlanBody plan={plan} ready={ready} />
      </div>
    </Drawer>
  );
}
