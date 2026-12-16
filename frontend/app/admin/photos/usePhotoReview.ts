// app/admin/photos/usePhotoReview.ts — AA-1414: the state of Content › Photos › Review: one list at a time (folders, places,
// wrong country), its page, the open counts of all three, and the answers. An answer takes the card away at once and is
// sent when its Undo toast closes (kit undoableToast); a refusal (409: somebody else was faster, or more photos came)
// brings the card back with the list as it is now.
// API: GET /admin/photos/review, POST /admin/photos/folders/{id}/decision, POST /admin/photos/review/places/decision.

import { useCallback, useEffect, useRef, useState } from "react";
import { undoableToast, useT, useToast } from "../../_kit";
import { itemKey, type Counts, type Decision, type ReviewItem, type ReviewList, type ReviewPage } from "@/lib/photoReview";
import { RV } from "./ReviewPanel.messages";

export const REVIEW_PAGE = 20;

/** The refusal of the API as one line. */
export function refusal(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) return String((detail as { message: unknown }).message);
  return String(status);
}

async function readPage(list: ReviewList, country: string, offset: number, limit: number): Promise<ReviewPage | null> {
  const qs = new URLSearchParams({ kind: list, limit: String(limit), offset: String(offset) });
  if (country) qs.set("country", country);
  const r = await fetch(`/api/admin/photos/review?${qs}`).catch(() => null);
  return r?.ok ? ((await r.json()) as ReviewPage) : null;
}

/** The open counts for the tab label, before the Review tab is opened. */
export function useReviewCounts(country: string, refreshKey: number): [Counts | null, (c: Counts) => void] {
  const [counts, setCounts] = useState<Counts | null>(null);
  useEffect(() => {
    let live = true;
    void readPage("folder", country, 0, 1).then((page) => { if (live) setCounts(page?.counts ?? null); });
    return () => { live = false; };
  }, [country, refreshKey]);
  return [counts, setCounts];
}

export function usePhotoReview(list: ReviewList, country: string, refreshKey: number, onCounts: (c: Counts) => void) {
  const t = useT(RV);
  const toast = useToast();
  const [page, setPage] = useState<ReviewPage | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [offset, setOffset] = useState(0);
  // answered cards whose toast is still open, or whose answer the list does not show yet
  const [answered, setAnswered] = useState<ReadonlySet<string>>(new Set());
  const asked = useRef(0);

  const load = useCallback(async () => {
    const turn = ++asked.current;
    const got = await readPage(list, country, offset, REVIEW_PAGE);
    if (turn !== asked.current) return;                      // another list or page was opened meanwhile
    if (!got) { setState("error"); return; }
    setPage(got);
    onCounts(got.counts);
    setState("ready");
    if (!got.items.length && offset > 0) setOffset(Math.max(0, offset - REVIEW_PAGE));      // the last page emptied
  }, [list, country, offset, onCounts]);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount / list / page change, as every admin page
  useEffect(() => { void load(); }, [load, refreshKey]);

  const show = useCallback((key: string, away: boolean) => setAnswered((cur) => {
    const next = new Set(cur);
    if (away) next.add(key); else next.delete(key);
    return next;
  }), []);

  const answer = useCallback((item: ReviewItem, decision: Decision, message: string) => {
    const key = itemKey(item);
    show(key, true);
    undoableToast(toast, message, {
      onUndo: () => show(key, false),
      onCommit: async () => {
        const r = await fetch(decision.url, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(decision.body), keepalive: true,
        }).catch(() => null);
        if (!r?.ok) {
          const body = await r?.json().catch(() => null);
          toast.error(t("failed", refusal((body as { detail?: unknown } | null)?.detail, r?.status ?? 0)));
        }
        await load();
        show(key, false);                                    // the new list does not have it any more, unless refused
      },
    });
  }, [load, show, t, toast]);

  return {
    items: (page?.items ?? []).filter((i) => !answered.has(itemKey(i))), total: page?.total ?? 0, state, offset, setOffset,
    reload: load, answer,
  };
}
