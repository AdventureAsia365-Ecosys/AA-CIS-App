"use client";
// app/admin/upload/ImportFlow.tsx — AA-1307: the import flow: choose files, upload, check, save, decide duplicates. Built
// from kit parts here because the kit has no ImportFlow component yet; when a second app imports files, the step row, the
// file card and the drop zone are what moves into the kit core (docs/implementation-notes/AA-1307.md).

import { ArrowRight } from "lucide-react";
import { Button, Callout, K, SPACE, TYPE, space, useT } from "../../_kit";
import { DuplicateReview } from "./DuplicateReview";
import { FileCard } from "./FileCard";
import { readyListLink, resultKind, showResult } from "./importFiles";
import { StepIndicator } from "./ImportSteps";
import { UP } from "./messages";
import { PreviewCards } from "./PreviewOutcome";
import { SelectFiles } from "./SelectFiles";
import { useImport, type ImportState } from "./useImport";
import { WaitingReview } from "./WaitingReview";

function Result({ flow }: { flow: ImportState }) {
  const t = useT(UP);
  const kind = resultKind(flow.files, flow.review);
  const { brought, waiting } = flow.review;
  const title = { ready: t("doneReady"), waiting: t("doneWaiting", waiting), decided: t("doneDecided"), nothing: t("toastNoNew") };
  return (
    <Callout testId="import-result" role="status" tone={kind === "ready" ? "success" : "info"} title={title[kind]}
      actions={
        <>
          <Button size="sm" onClick={flow.reset}>{t("uploadMore")}</Button>
          <a href={readyListLink(flow.files, brought)} style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs,
            fontSize: TYPE.small, fontWeight: 600, color: K.accentDeep }}>
            {t("goToReady")} <ArrowRight size={14} aria-hidden />
          </a>
        </>
      }
    >
      {kind === "ready" && waiting > 0 ? t("doneWaiting", waiting) : undefined}
    </Callout>
  );
}

function SaveBar({ flow }: { flow: ImportState }) {
  const t = useT(UP);
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.md }}>
      <Button variant="secondary" onClick={flow.reset}>{t("uploadAnother")}</Button>
      <Button variant="primary" disabled={flow.saveable.length === 0} onClick={() => void flow.save(flow.saveable)}>
        {t("confirmSave", flow.saveable.length)} <ArrowRight size={14} />
      </Button>
    </div>
  );
}

function StartedFlow({ flow }: { flow: ImportState }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: space(5) }}>
      {flow.step === 3 && <PreviewCards results={flow.files.map((f) => f.parseResult)} files={flow.files.length} />}
      {flow.files.map((f) => <FileCard key={f.id} file={f} flow={flow} />)}
      {flow.duplicatesOpen && (   // not only at step 5: a retry of one file must keep the picks made for the others
        <DuplicateReview batchIds={flow.dupBatchIds} busy={flow.busy} onDone={flow.closeDuplicates}
          onTour={flow.decisionBroughtTour} />
      )}
      {showResult(flow.files, flow.duplicatesOpen) && <Result flow={flow} />}
      {flow.step === 3 && <SaveBar flow={flow} />}
    </div>
  );
}

export function ImportFlow({ onSaved, refreshKey }: { onSaved: () => void; refreshKey: number }) {
  const flow = useImport(onSaved);
  const { step } = flow;
  return (
    <div>
      <StepIndicator step={step} />
      {step === 1 ? <SelectFiles flow={flow} /> : <StartedFlow flow={flow} />}
      <WaitingReview openIds={flow.dupBatchIds} refreshKey={refreshKey} onTour={onSaved} />
    </div>
  );
}
