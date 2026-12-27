"use client";
// app/admin/_components/PlaceCoverPicker.tsx — AA-1452: "Set as cover" on any matched photo of a place, with undo. Used
// by Content › Places › Covers (a drawer per place). Same pattern as the tour cover (TourCoverPicker.tsx, AA-1435).
//
// The choice is saved at once (POST /admin/photos/places/{id}/cover); the toast offers Undo, which puts the previous cover
// back (or the automatic one) unless someone chose another photo since (409 cover_changed: reload). The API then tells
// TripPlanner to drop its cached pages and queues the tour sync check. Logic: lib/placeCover.ts.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  ApiError, Badge, Button, K, Section, apiGet, apiSend, useCanWrite, useFormat, useT, useToast, SPACE, TYPE,
} from "../../_kit";
import {
  placeChooseBody, placeCoverQueryKey, placeCoverState, placeCoverUrl, placeTileView, placeUndoBody,
  type PlaceCover, type PlaceCoverBody, type PlaceCoverChosen, type PlacePhoto,
} from "@/lib/placeCover";
import { PLACE_COVER_MSG } from "./PlaceCoverPicker.messages";

const THUMB_H = 72;   // thumbnail height in px (layout, not a policy value)

function useChoose(placeId: string, onChanged?: () => void) {
  const t = useT(PLACE_COVER_MSG);
  const toast = useToast();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const announce = (done: PlaceCoverChosen, isUndo: boolean) => {
    if (done.changed) onChanged?.();
    if (isUndo) toast.success(t("undone"), 4000);
    else if (done.changed) {
      toast.success(done.chosen_photo_id ? t("saved") : t("cleared"),
        { action: { label: t("undo"), onClick: () => void send(placeUndoBody(done), true) } });
    }
  };
  const send = async (body: PlaceCoverBody, isUndo: boolean) => {
    setBusy(true);
    try {
      const done = await apiSend<PlaceCoverChosen>(placeCoverUrl(placeId), { method: "POST", body });
      qc.setQueryData(placeCoverQueryKey(placeId), done.place);
      announce(done, isUndo);
    } catch (e) {
      if (e instanceof ApiError && e.code === "cover_changed") void qc.invalidateQueries({ queryKey: placeCoverQueryKey(placeId) });
      toast.error(e instanceof ApiError || e instanceof Error ? e.message : String(e), 6000);
    } finally {
      setBusy(false);
    }
  };
  return { busy, choose: (photoId: string | null) => void send(placeChooseBody(photoId), false) };
}

type TileProps = { photo: PlacePhoto; place: PlaceCover; writer: boolean; busy: boolean; onChoose: (id: string) => void };

function Thumb({ photo, isCover }: { photo: PlacePhoto; isCover: boolean }) {
  const t = useT(PLACE_COVER_MSG);
  if (!photo.url_small) {
    return (
      <div style={{ width: THUMB_H * 1.5, height: THUMB_H, borderRadius: 6, background: K.line2, display: "grid",
        placeItems: "center", fontSize: TYPE.caption, color: K.muted }}>{t("noFile")}</div>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element -- public redirect URL, small thumbnails
    <img src={photo.url_small} alt={t("photoAlt", photo.place_label || photo.file_name)} loading="lazy"
      style={{ width: THUMB_H * 1.5, height: THUMB_H, objectFit: "cover", borderRadius: 6, background: K.line2,
        outline: isCover ? `2px solid ${K.accent}` : undefined }} />
  );
}

function PhotoTile({ photo, place, writer, busy, onChoose }: TileProps) {
  const t = useT(PLACE_COVER_MSG);
  const view = placeTileView(place, photo, writer);
  return (
    <div data-testid="place-cover-photo" style={{ display: "grid", gap: SPACE.xs, width: THUMB_H * 1.5 }}>
      <Thumb photo={photo} isCover={view.badge} />
      <span style={{ fontSize: TYPE.caption, color: K.muted, overflowWrap: "anywhere" }}>
        {photo.place_label || photo.file_name}
      </span>
      <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap", alignItems: "center" }}>
        {view.badge && <Badge tone="success">{t("isCover")}</Badge>}
        {view.button && (
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => onChoose(photo.photo_id)}
            ariaLabel={`${t("setCover")}: ${photo.place_label || photo.file_name}`}>{t("setCover")}</Button>
        )}
      </div>
    </div>
  );
}

function StateLine({ place }: { place: PlaceCover }) {
  const t = useT(PLACE_COVER_MSG);
  const { formatDateTime } = useFormat();
  const state = placeCoverState(place);
  const tone = state === "chosen" ? "success" : state === "automatic" ? "neutral" : "warning";
  return (
    <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
      <span style={{ fontSize: TYPE.small, color: K.body }}>{t("current")}:</span>
      <Badge tone={tone}>{t(state)}</Badge>
      {state === "chosen" && place.chosen_by && place.chosen_at && (
        <span style={{ fontSize: TYPE.caption, color: K.muted }}>
          {t("chosenBy", place.chosen_by.replace(/^admin:/, ""), formatDateTime(place.chosen_at))}
        </span>
      )}
    </div>
  );
}

function PlacePhotos({ place, writer, busy, onChoose }: {
  place: PlaceCover; writer: boolean; busy: boolean; onChoose: (id: string | null) => void;
}) {
  const t = useT(PLACE_COVER_MSG);
  return (
    <>
      {place.merged && <p role="status" style={{ margin: 0, fontSize: TYPE.small }}>{t("merged")}</p>}
      <StateLine place={place} />
      {!place.photos.length && <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{t("noPhotos")}</p>}
      <div style={{ display: "flex", gap: SPACE.md, flexWrap: "wrap" }}>
        {place.photos.map((p) => (
          <PhotoTile key={p.photo_id} photo={p} place={place} writer={writer} busy={busy} onChoose={onChoose} />
        ))}
      </div>
      {writer && place.chosen_photo_id && (
        <div>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => onChoose(null)}
            testId="place-cover-automatic">{t("useAutomatic")}</Button>
        </div>
      )}
      {!writer && <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("readOnly")}</span>}
    </>
  );
}

/** The cover picker of one place. `bare`: no Section frame (inside a drawer that has its own title). `onChanged`: a
 * choice or an undo was saved (the list refreshes its row). */
export function PlaceCoverPicker({ placeId, bare = false, onChanged }: {
  placeId: string; bare?: boolean; onChanged?: () => void;
}) {
  const t = useT(PLACE_COVER_MSG);
  const writer = useCanWrite("photos.write");
  const q = useQuery({ queryKey: placeCoverQueryKey(placeId), retry: false,
    queryFn: () => apiGet<PlaceCover>(placeCoverUrl(placeId)) });
  const { busy, choose } = useChoose(placeId, onChanged);
  const place = q.data;
  const body = (
    <div style={{ display: "grid", gap: SPACE.sm }} data-testid="place-cover">
      <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{t("hint")}</p>
      {q.isError && <p role="alert" style={{ margin: 0, color: K.danger }}>{(q.error as Error)?.message}</p>}
      {!place && !q.isError && <p style={{ margin: 0, color: K.muted }}>…</p>}
      {place && <PlacePhotos place={place} writer={writer} busy={busy} onChoose={choose} />}
    </div>
  );
  return bare ? body : <Section title={t("title")} testId="place-cover-panel">{body}</Section>;
}
