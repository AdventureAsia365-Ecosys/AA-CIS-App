"use client";
// app/admin/photos/ReviewPanel.tsx — AA-1414 (CIS 548): the "Review" tab of Content › Photos. Three lists a person works
// through: the Drive folders whose tour the match is not sure about, the photos whose place it is not sure about (one card
// per name), and the photos that seem to show another country (hidden until answered). An answer is stored when its Undo
// toast closes (usePhotoReview.ts); taking photos off a tour travellers can see asks first. Answering needs photos.write
// (the backend refuses too); others see the lists. ?list=folder|place|country opens one (a link from elsewhere).

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { Button, Callout, EmptyState, K, SegmentedControl, SPACE, TableSkeleton, TYPE, useCanWrite, useConfirm,
  useT } from "../../_kit";
import { LoadError } from "../../_kit/core/LoadError";
import { folderDecision, isFolder, itemKey, labelDecision, labelLeavesPublishedTour, leavesPublishedTour, listOf,
  NO_COUNTS, type Counts, type FolderAction, type FolderItem, type LabelAction, type LabelItem, type PlaceRef,
  type ReviewItem, type ReviewList } from "@/lib/photoReview";
import { FolderCard, LabelCard } from "./ReviewCards";
import { CoverDrawer, type CoverTour } from "./CoverDrawer";
import { ReviewPicker, type Picked } from "./ReviewPicker";
import { RV } from "./ReviewPanel.messages";
import { REVIEW_PAGE, usePhotoReview } from "./usePhotoReview";

const LIST = {
  folder: { label: "listFolder", hint: "hintFolder", empty: "emptyFolder" },
  place: { label: "listPlace", hint: "hintPlace", empty: "emptyPlace" },
  country: { label: "listCountry", hint: "hintCountry", empty: "emptyCountry" },
} as const;

/** What the toast says about an answer. */
function useSaid() {
  const t = useT(RV);
  return {
    folder(item: FolderItem, action: FolderAction, tour?: Picked): string {
      const name = item.folder_name || item.folder_path || item.source;
      if (action === "link") return t("didLink", name, tour?.name ?? "");
      if (action === "reject_candidate") return t("didRejectTour", name, tour?.name ?? "");
      return t(action === "library" ? "didLibrary" : "didNoTour", name);
    },
    label(item: LabelItem, action: LabelAction, place?: { name: string }): string {
      const name = item.label || t("noName");
      if (action === "reject") return t("didReject", name);
      if (action === "dismiss") return t(item.kind === "wrong_country" ? "didRightHere" : "didDismiss", name);
      return t("didPlace", name, place?.name ?? item.found_country ?? "");
    },
  };
}

function Pager({ offset, total, onMove }: { offset: number; total: number; onMove: (offset: number) => void }) {
  const t = useT(RV);
  if (total <= REVIEW_PAGE) return null;
  return (
    <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", justifyContent: "flex-end", flexWrap: "wrap" }}>
      <span style={{ fontSize: TYPE.small, color: K.muted }}>{t("page", offset + 1, Math.min(total, offset + REVIEW_PAGE), total)}</span>
      <Button size="sm" disabled={offset === 0} onClick={() => onMove(Math.max(0, offset - REVIEW_PAGE))}>{t("prev")}</Button>
      <Button size="sm" disabled={offset + REVIEW_PAGE >= total} onClick={() => onMove(offset + REVIEW_PAGE)}>{t("next")}</Button>
    </div>
  );
}

/** One list. The parent gives it a new `key` per list and country, so each starts at its first page. */
function ReviewItems({ list, country, refreshKey, onCounts }: {
  list: ReviewList; country: string; refreshKey: number; onCounts: (c: Counts) => void;
}) {
  const t = useT(RV);
  const said = useSaid();
  const canWrite = useCanWrite("photos.write");
  const { items, total, state, offset, setOffset, reload, answer } = usePhotoReview(list, country, refreshKey, onCounts);
  const { confirm, confirmDialog } = useConfirm();
  const [picking, setPicking] = useState<ReviewItem | null>(null);
  const [cover, setCover] = useState<CoverTour | null>(null);   // AA-1435

  async function answerFolder(item: FolderItem, action: FolderAction, tour?: Picked) {
    if (leavesPublishedTour(item, action, tour?.id)) {
      const ok = await confirm({ title: t("confirmTitle"), objectLabel: t("confirmObject"), object: item.tour?.name,
        body: t("confirmBody", item.photos), consequence: t("confirmConsequence"), confirmLabel: t("confirmAction") });
      if (!ok) return;
    }
    answer(item, folderDecision(item, action, tour?.id), said.folder(item, action, tour));
  }
  async function answerLabel(item: LabelItem, action: LabelAction, place?: PlaceRef) {
    if (labelLeavesPublishedTour(item, action, place)) {
      const rejected = action === "reject";
      const ok = await confirm({ title: t("confirmLabelTitle"), objectLabel: t("confirmTours"),
        object: t("tourNames", item.live.tours.join(", "), item.live.tour_count - item.live.tours.length),
        body: t("confirmLabelBody", item.live.photos), consequence: t(rejected ? "confirmReject" : "confirmAbroad"),
        confirmLabel: t(rejected ? "reject" : "confirmAction") });
      if (!ok) return;
    }
    answer(item, labelDecision(item, action, place?.destination_id), said.label(item, action, place));
  }

  function pick(found: Picked) {
    if (!picking) return;
    setPicking(null);
    if (isFolder(picking)) void answerFolder(picking, "link", found);
    else void answerLabel(picking, "set", { destination_id: found.id, name: found.name, country_iso2: found.country_iso2 });
  }

  if (state === "loading") return <div role="status" aria-label={t("loading")}><TableSkeleton rows={4} cols={2} /></div>;
  if (state === "error") return <LoadError what={t("loadFailed")} onRetry={reload} testId="photo-review-error" />;
  return (
    <div style={{ display: "grid", gap: SPACE.md }}>
      {confirmDialog}
      {items.length === 0 && <EmptyState title={t("emptyTitle")} description={t(LIST[list].empty)} />}
      {items.map((item) => (isFolder(item)
        ? <FolderCard key={itemKey(item)} item={item} canWrite={canWrite} onSearch={() => setPicking(item)}
            onAnswer={(action, tour) => void answerFolder(item, action, tour)} onCover={setCover} />
        : <LabelCard key={itemKey(item)} item={item} canWrite={canWrite} onSearch={() => setPicking(item)}
            onAnswer={(action, place) => void answerLabel(item, action, place)} />))}
      <Pager offset={offset} total={total} onMove={setOffset} />
      {picking && <ReviewPicker key={itemKey(picking)} what={isFolder(picking) ? "tour" : "place"} onPick={pick}
        onClose={() => setPicking(null)} />}
      <CoverDrawer tour={cover} onClose={() => setCover(null)} />
    </div>
  );
}

export function ReviewPanel({ country, refreshKey, counts, onCounts }: {
  country: string; refreshKey: number; counts: Counts | null; onCounts: (c: Counts) => void;
}) {
  const t = useT(RV);
  const canWrite = useCanWrite("photos.write");
  const [list, setList] = useState<ReviewList>(listOf(useSearchParams().get("list")));
  const n = counts ?? NO_COUNTS;
  return (
    <div style={{ display: "grid", gap: SPACE.md }} data-testid="photo-review">
      <p style={{ margin: 0, fontSize: TYPE.small, color: K.body }}>{t("intro")}</p>
      {!canWrite && <Callout tone="info">{t("readOnly")}</Callout>}
      <SegmentedControl<ReviewList> label={t("lists")} value={list} onChange={setList} testId="photo-review-lists"
        options={(["folder", "place", "country"] as const).map((k) => ({ value: k, label: t(LIST[k].label), count: n[k].items }))} />
      <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{t(LIST[list].hint)}</p>
      <ReviewItems key={`${list}|${country}`} list={list} country={country} refreshKey={refreshKey} onCounts={onCounts} />
    </div>
  );
}
