"use client";
// app/admin/upload/useImport.ts — AA-1307: the state and the actions of the import flow. Each file keeps its own state
// (its preview stays while it is saved, a retry touches that file only); the step is read from the files (flowStep).
// AA-1488: the preview and the save are jobs; a reload finds the jobs of this tab (importStore.ts) and waits for them.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT, useToast } from "../../_kit";
import { UP } from "./messages";
import { readLimits, storeFile } from "./importApi";
import {
  filesToSave, flowStep, isBusy, sortChosen, type CommitResponse, type DryRunResponse, type ImportFile,
  type ReviewOutcome, type UploadLimits,
} from "./importFiles";
import { followJob, startJob, type JobRequest, type JobWords } from "./importJob";
import {
  endNextPreview, forgetImport, forgetImports, keepImport, keptImports, markReviewed, restoredFile, type KeptImport,
  type NextPreview,
} from "./importStore";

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

/** The batch to open in Duplicate Review, when the save left rows for it. */
const stagedBatch = (r: CommitResponse) => ((r.tours_staged ?? 0) > 0 && r.batch_id ? r.batch_id : null);

function useJobWords() {
  const t = useT(UP);
  return useMemo(() => {
    const words = (start: JobWords["start"]): JobWords => ({
      start, cancelled: t("jobCancelled"), expired: t("previewExpired"), lost: t("jobLost"),
      stopped: (why) => (why ? t("jobStoppedWhy", why) : t("jobStopped")),
    });
    return { preview: words((s) => t("parseFailed", s)), save: words((s) => t("commitFailed", s)) };
  }, [t]);
}

export function useImport(onSaved: () => void) {
  const t = useT(UP);
  const toast = useToast();
  const { limits, error: limitsError, retry: retryLimits } = useUploadLimits();
  const [files, setFiles] = useState<ImportFile[]>([]);
  const [started, setStarted] = useState(false);
  const [refused, setRefused] = useState("");
  const [dupBatchIds, setDupBatchIds] = useState<string[]>([]);
  const [review, setReview] = useState<ReviewOutcome>(NO_REVIEW);
  const words = useJobWords();
  const page = useRef<AbortController | null>(null);      // stops the asking when the page is closed

  const update = useCallback((id: string, change: Partial<ImportFile>) =>
    setFiles((prev) => prev.map((f) => (f.id === id ? { ...f, ...change } : f))), []);

  /** Waits for the job of a preview or a save; the card shows where it is. */
  const follow = useCallback(async <T,>(id: string, jobId: string, w: JobWords): Promise<T> => {
    try {
      return await followJob<T>(jobId, w, { signal: page.current?.signal, onProgress: (progress) => update(id, { progress }) });
    } finally {
      update(id, { progress: undefined });
    }
  }, [update]);

  /** Waits for a check of a file that already has a preview, and keeps its answer or drops it. */
  const followNext = useCallback(async (id: string, previewJob: string): Promise<DryRunResponse> => {
    try {
      const result = await follow<DryRunResponse>(id, previewJob, words.preview);
      endNextPreview(id, previewJob, true);
      return result;
    } catch (err) {
      // A lost connection is not a failed job: the next reload looks for it again.
      if (reason(err, "") !== words.preview.lost) endNextPreview(id, previewJob, false);
      throw err;
    }
  }, [follow, words]);

  async function preview(f: ImportFile, q: JobRequest): Promise<DryRunResponse> {
    const previewJob = await startJob(q, true, words.preview);
    const asked = { previewJob, tabs: q.tabs, matches: q.matches };
    // A file already on the page keeps its last preview until the new one is there; a reload finds both.
    const again = f.status === "parsed" || f.status === "blocked-file";
    keepImport(f, again ? { next: asked } : { s3Key: q.s3Key, ...asked, next: undefined });
    return again ? followNext(f.id, previewJob) : follow<DryRunResponse>(f.id, previewJob, words.preview);
  }

  /** Reads a stored file again with other tabs or another match list; it cannot be saved until the answer is there. */
  async function previewAgain(f: ImportFile, change: Pick<JobRequest, "tabs"> | Pick<JobRequest, "matches">) {
    update(f.id, { rechecking: true });
    try {
      return await preview(f, { s3Key: f.s3Key ?? "", tabs: f.tabs, matches: f.matches, ...change });
    } finally {
      update(f.id, { rechecking: undefined });
    }
  }

  const showPreview = useCallback((id: string, parseResult: DryRunResponse) =>
    update(id, { status: parseResult.status === "blocked" ? "blocked-file" : "parsed", parseResult }), [update]);

  /** After a reload: the preview with other tabs or a match list. False when it failed; the last preview is shown then. */
  const restoreNext = useCallback(async (id: string, { previewJob, tabs, matches }: NextPreview): Promise<boolean> => {
    try {
      const result = await followNext(id, previewJob);
      update(id, { tabs, matches });
      showPreview(id, result);
      return true;
    } catch (err) {
      toast.error(reason(err, t("uploadFailed")));
      return false;
    }
  }, [followNext, showPreview, t, toast, update]);

  /** The jobs this tab started before a reload: each card comes back and waits for its job, or shows how it ended. */
  const restore = useCallback(async (k: KeptImport) => {
    try {
      if (k.saveJob) {
        const commitResult = await follow<CommitResponse>(k.id, k.saveJob, words.save);
        update(k.id, { status: "done", commitResult });
        const batch = stagedBatch(commitResult);
        if (batch && !k.reviewed) setDupBatchIds((prev) => (prev.includes(batch) ? prev : [...prev, batch]));
        onSaved();
      } else if (k.next && await restoreNext(k.id, k.next)) {
        return;
      } else if (k.previewJob) {
        showPreview(k.id, await follow<DryRunResponse>(k.id, k.previewJob, words.preview));
      }
    } catch (err) {
      const why = reason(err, t("uploadFailed"));
      update(k.id, { status: "error", ...(k.saveJob ? { commitError: why } : { parseError: why }) });
    }
  }, [follow, onSaved, restoreNext, showPreview, t, update, words]);

  const restoreRef = useRef(restore);
  useEffect(() => { restoreRef.current = restore; }, [restore]);
  useEffect(() => {
    const open = new AbortController();
    page.current = open;
    void Promise.resolve(keptImports()).then((kept) => {
      if (kept.length === 0 || open.signal.aborted) return;
      setFiles(kept.map(restoredFile));
      setStarted(true);
      kept.forEach((k) => void restoreRef.current(k));
    });
    return () => open.abort();
  }, []);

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
      // After a reload the browser no longer has the file: the uploaded copy is read again.
      const s3Key = f.file instanceof File
        ? await storeFile(f.file, { url: (s) => t("uploadUrlFailed", s), put: (s) => t("storeFailed", s) })
        : f.s3Key ?? "";
      update(f.id, { status: "parsing", s3Key });
      showPreview(f.id, await preview(f, { s3Key, tabs: f.tabs, matches: f.matches }));
    } catch (err) {
      update(f.id, { status: "error", parseError: reason(err, t("uploadFailed")) });
      void retryLimits();
    }
  }

  /** Saves one file; null when it failed (the card says why and offers a retry). */
  async function saveOne(f: ImportFile): Promise<CommitResponse | null> {
    try {
      const saveJob = await startJob({ s3Key: f.s3Key ?? "", tabs: f.tabs, matches: f.matches }, false, words.save);
      keepImport(f, { saveJob, next: undefined });
      const commitResult = await follow<CommitResponse>(f.id, saveJob, words.save);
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
    const staged = saved.map(stagedBatch).filter((b): b is string => b !== null);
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
    files, limits, limitsError, retryLimits, refused, dupBatchIds, duplicatesOpen, review, update, add,
    busy: isBusy(files),
    step: flowStep(files, started, duplicatesOpen),
    saveable: filesToSave(files, limits?.max_tours ?? 0),
    remove: (id: string) => { forgetImport(id); setFiles((prev) => prev.filter((f) => f.id !== id)); },
    start: () => { setStarted(true); void Promise.all(files.map(read)); },
    save,
    previewAgain,
    /** A failed save is saved again; a failed upload or preview is read again. */
    retry: (f: ImportFile) => void (f.commitError ? save([f]) : read(f)),
    decisionBroughtTour: () => setReview((prev) => ({ ...prev, brought: prev.brought + 1 })),
    /** Closes the review of these imports only: a file saved in the meantime keeps its own review open. */
    closeDuplicates: (batchIds: string[], waiting: number) => {
      markReviewed(batchIds);      // the batch of an import is its save job
      setDupBatchIds((prev) => prev.filter((id) => !batchIds.includes(id)));
      setReview((prev) => ({ ...prev, waiting: prev.waiting + waiting }));
    },
    reset: () => {
      forgetImports();
      setFiles([]); setStarted(false); setRefused(""); setDupBatchIds([]); setReview(NO_REVIEW);
      void retryLimits();
    },
  };
}

export type ImportState = ReturnType<typeof useImport>;
