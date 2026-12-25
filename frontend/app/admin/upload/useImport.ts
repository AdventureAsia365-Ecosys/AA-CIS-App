"use client";
// app/admin/upload/useImport.ts — AA-1307: the state and the actions of the import flow. Each file keeps its own state
// (its preview stays while it is saved, a retry touches that file only); the step is read from the files (flowStep).

import { useCallback, useEffect, useState } from "react";
import { useT, useToast } from "../../_kit";
import { UP } from "./messages";
import { previewFile, readLimits, saveFile, storeFile } from "./importApi";
import {
  clampTours, filesToSave, flowStep, isBusy, sortChosen, toursAsked, type CommitResponse, type ImportFile, type ReviewOutcome,
  type UploadLimits,
} from "./importFiles";

const NO_REVIEW: ReviewOutcome = { brought: 0, waiting: 0 };

const reason = (err: unknown, fallback: string) => (err instanceof Error && err.message ? err.message : fallback);

/** The limits in force (one API answer); `retry` reads them again: an administrator may change them meanwhile. */
function useUploadLimits() {
  const t = useT(UP);
  const [limits, setLimits] = useState<UploadLimits | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => readLimits((s) => t("limitsFailed", s))
    .then((l) => { setLimits(l); setError(""); })
    .catch((e) => setError(reason(e, t("limitsFailed", 0)))), [t]);
  useEffect(() => { void load(); }, [load]);
  return { limits, error, retry: load };
}

export function useImport(onSaved: () => void) {
  const t = useT(UP);
  const toast = useToast();
  const { limits, error: limitsError, retry: retryLimits } = useUploadLimits();
  const [files, setFiles] = useState<ImportFile[]>([]);
  const [started, setStarted] = useState(false);
  const [refused, setRefused] = useState("");
  const [asked, setAsked] = useState<number | null>(null);
  const [dupBatchIds, setDupBatchIds] = useState<string[]>([]);
  const [review, setReview] = useState<ReviewOutcome>(NO_REVIEW);
  const maxTours = toursAsked(asked, limits);

  const update = useCallback((id: string, change: Partial<ImportFile>) =>
    setFiles((prev) => prev.map((f) => (f.id === id ? { ...f, ...change } : f))), []);

  function add(chosen: File[]) {
    if (!limits) return;
    const { taken, tooLarge, wrongType } = sortChosen(chosen, limits.max_file_mb);
    setRefused([
      wrongType.length ? t("onlyXlsx", wrongType.join(", ")) : "",
      tooLarge.length ? t("tooLarge", tooLarge.join(", "), limits.max_file_mb) : "",
    ].filter(Boolean).join(" "));
    setFiles((prev) => [...prev, ...taken.map((file) => ({
      id: `${file.name}-${Date.now()}-${Math.random()}`, file, status: "pending" as const, expanded: false,
    }))]);
  }

  /** Stores and previews one file. */
  async function read(f: ImportFile) {
    try {
      update(f.id, { status: "uploading", parseError: undefined });
      const s3Key = await storeFile(f.file, { url: (s) => t("uploadUrlFailed", s), put: (s) => t("storeFailed", s) });
      update(f.id, { status: "parsing", s3Key });
      const parseResult = await previewFile({ s3Key, maxTours, tabs: f.tabs }, (s) => t("parseFailed", s));
      update(f.id, { status: parseResult.status === "blocked" ? "blocked-file" : "parsed", parseResult });
    } catch (err) {
      update(f.id, { status: "error", parseError: reason(err, t("uploadFailed")) });
      void retryLimits();
    }
  }

  /** Saves one file; null when it failed (the card says why and offers a retry). */
  async function saveOne(f: ImportFile): Promise<CommitResponse | null> {
    try {
      const commitResult = await saveFile({ s3Key: f.s3Key ?? "", tabs: f.tabs }, (s) => t("commitFailed", s));
      update(f.id, { status: "done", commitResult });
      return commitResult;
    } catch (err) {
      update(f.id, { status: "error", commitError: reason(err, t("commitFailedShort")) });
      void retryLimits();
      return null;
    }
  }

  async function save(chosen: ImportFile[]) {
    if (chosen.length === 0) return;
    const ids = new Set(chosen.map((f) => f.id));
    setFiles((prev) => prev.map((f) => (ids.has(f.id) ? { ...f, status: "committing", commitError: undefined } : f)));
    const results = await Promise.all(chosen.map(saveOne));
    const saved = results.filter((r): r is CommitResponse => r !== null);
    const staged = saved.filter((r) => (r.tours_staged ?? 0) > 0 && r.batch_id).map((r) => r.batch_id as string);
    const landed = saved.some((r) => (r.tours_written ?? r.tour_count ?? 0) > 0);
    if (staged.length) setDupBatchIds((prev) => [...prev, ...staged]);
    onSaved();
    if (saved.length < results.length) toast.error(t("toastSomeFailed", results.length - saved.length));
    if (staged.length) toast.success(t("toastDups"));
    else if (landed) toast.success(t("toastSaved"));
    else if (saved.length) toast.info(t("toastNoNew"));
  }

  const duplicatesOpen = dupBatchIds.length > 0;
  return {
    files, limits, limitsError, retryLimits, refused, maxTours, dupBatchIds, duplicatesOpen, review, update, add,
    busy: isBusy(files),
    step: flowStep(files, started, duplicatesOpen),
    saveable: filesToSave(files, limits?.max_tours ?? 0),
    setMaxTours: (n: number) => setAsked(clampTours(n, limits?.max_tours ?? 1)),
    remove: (id: string) => setFiles((prev) => prev.filter((f) => f.id !== id)),
    start: () => { setStarted(true); void Promise.all(files.map(read)); },
    save,
    /** A failed save is saved again; a failed upload or preview is read again. */
    retry: (f: ImportFile) => void (f.commitError ? save([f]) : read(f)),
    decisionBroughtTour: () => setReview((prev) => ({ ...prev, brought: prev.brought + 1 })),
    /** Closes the review of these imports only: a file saved in the meantime keeps its own review open. */
    closeDuplicates: (batchIds: string[], waiting: number) => {
      setDupBatchIds((prev) => prev.filter((id) => !batchIds.includes(id)));
      setReview((prev) => ({ ...prev, waiting: prev.waiting + waiting }));
    },
    reset: () => {
      setFiles([]); setStarted(false); setRefused(""); setAsked(null); setDupBatchIds([]); setReview(NO_REVIEW);
      void retryLimits();
    },
  };
}

export type ImportState = ReturnType<typeof useImport>;
