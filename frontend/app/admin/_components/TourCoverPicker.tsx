"use client";
// app/admin/_components/TourCoverPicker.tsx — AA-1435: "Set as cover" on any matched photo of a tour, with undo. Used
// by the tour editor (content workspace, beside the facts) and by Content › Photos › Tours (a drawer per tour).
//
// The choice is saved at once (POST /admin/photos/tours/{id}/cover); the toast offers Undo, which puts the previous
// cover back (or the automatic one) unless someone chose another photo since (409 cover_changed: reload). The API then
// tells TripPlanner to drop its cached pages and queues the tour sync check. A hand-made tour takes its cover from its
// facts (the Facts tab's image picker), so the picker only says so. Logic: lib/tourCover.ts.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  ApiError, Badge, Button, K, Section, apiGet, apiSend, useCanWrite, useT, useToast, SPACE, TYPE,
} from "../../_kit";
import {
  chooseBody, coverQueryKey, coverState, coverUrl, tileView, undoBody, type CoverBody, type CoverChosen,
  type CoverPhoto, type TourCover,
} from "@/lib/tourCover";
import { COVER_MSG } from "./TourCoverPicker.messages";

const THUMB_H = 72;   // thumbnail height in px (layout, not a policy value)

function useChoose(tourId: string) {
  const t = useT(COVER_MSG);
  const toast = useToast();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const send = async (body: CoverBody, isUndo: boolean) => {
    setBusy(true);
    try {
      const done = await apiSend<CoverChosen>(coverUrl(tourId), { method: "POST", body });
      qc.setQueryData(coverQueryKey(tourId), done.tour);
      void qc.invalidateQueries({ queryKey: ["content-workspace-tour", tourId] });
      if (isUndo) toast.success(t("undone"), 4000);
      else if (done.changed) {
        toast.success(done.chosen_photo_id ? t("saved") : t("cleared"),
          { action: { label: t("undo"), onClick: () => void send(undoBody(done), true) } });
      }
    } catch (e) {
      if (e instanceof ApiError && e.code === "cover_changed") void qc.invalidateQueries({ queryKey: coverQueryKey(tourId) });
      toast.error(e instanceof ApiError || e instanceof Error ? e.message : String(e), 6000);
    } finally {
      setBusy(false);
    }
  };
  return { busy, choose: (photoId: string | null) => void send(chooseBody(photoId), false) };
}

type TileProps = { photo: CoverPhoto; tour: TourCover; writer: boolean; busy: boolean; onChoose: (id: string) => void };

function Thumb({ photo, isCover }: { photo: CoverPhoto; isCover: boolean }) {
  const t = useT(COVER_MSG);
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

/** Under a tile: the cover badge, the country-cover note (changed in the sheet), and/or "Set as cover" (logic: tileView;
 * the automatic cover shows the badge AND the button, so staff can pin the photo they see). */
function TileAction({ photo, tour, writer, busy, onChoose }: TileProps) {
  const t = useT(COVER_MSG);
  const view = tileView(tour, photo, writer);
  if (!view.badge && !view.countryNote && !view.button) return null;
  return (
    <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap", alignItems: "center" }}>
      {view.badge && <Badge tone="success">{t("isCover")}</Badge>}
      {view.countryNote && <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("countryCover")}</span>}
      {view.button && (
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => onChoose(photo.photo_id)}
          ariaLabel={`${t("setCover")}: ${photo.place_label || photo.file_name}`}>{t("setCover")}</Button>
      )}
    </div>
  );
}

function PhotoTile(props: TileProps) {
  const { photo, tour } = props;
  return (
    <div data-testid="tour-cover-photo" style={{ display: "grid", gap: SPACE.xs, width: THUMB_H * 1.5 }}>
      <Thumb photo={photo} isCover={tour.cover?.photo_id === photo.photo_id} />
      <span style={{ fontSize: TYPE.caption, color: K.muted, overflowWrap: "anywhere" }}>
        {photo.place_label || photo.file_name}
      </span>
      <TileAction {...props} />
    </div>
  );
}

function StateLine({ tour }: { tour: TourCover }) {
  const t = useT(COVER_MSG);
  const state = coverState(tour);
  const tone = state === "chosen" ? "success" : state === "automatic" ? "neutral" : "warning";
  return (
    <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
      <span style={{ fontSize: TYPE.small, color: K.body }}>{t("current")}:</span>
      <Badge tone={tone}>{t(state)}</Badge>
    </div>
  );
}

/** A hand-made tour: where its cover is chosen. A sheet tour: the state line, its photos, "Use the automatic cover". */
function TourPhotos({ tour, writer, busy, onChoose }: {
  tour: TourCover; writer: boolean; busy: boolean; onChoose: (id: string | null) => void;
}) {
  const t = useT(COVER_MSG);
  if (tour.hand_made) return <p role="status" style={{ margin: 0, fontSize: TYPE.small }}>{t("handMade")}</p>;
  return (
    <>
      <StateLine tour={tour} />
      {!tour.photos.length && <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{t("noPhotos")}</p>}
      <div style={{ display: "flex", gap: SPACE.md, flexWrap: "wrap" }}>
        {tour.photos.map((p) => (
          <PhotoTile key={p.photo_id} photo={p} tour={tour} writer={writer} busy={busy} onChoose={onChoose} />
        ))}
      </div>
      {writer && tour.chosen_photo_id && (
        <div>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => onChoose(null)}
            testId="tour-cover-automatic">{t("useAutomatic")}</Button>
        </div>
      )}
      {!writer && <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("readOnly")}</span>}
    </>
  );
}

/** The cover picker of one tour. `bare`: no Section frame (inside a drawer that has its own title). */
export function TourCoverPicker({ tourId, bare = false }: { tourId: string; bare?: boolean }) {
  const t = useT(COVER_MSG);
  const writer = useCanWrite("photos.write");
  const q = useQuery({ queryKey: coverQueryKey(tourId), retry: false,
    queryFn: () => apiGet<TourCover>(coverUrl(tourId)) });
  const { busy, choose } = useChoose(tourId);
  const tour = q.data;
  const body = (
    <div style={{ display: "grid", gap: SPACE.sm }} data-testid="tour-cover">
      <p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{t("hint")}</p>
      {q.isError && <p role="alert" style={{ margin: 0, color: K.danger }}>{(q.error as Error)?.message}</p>}
      {!tour && !q.isError && <p style={{ margin: 0, color: K.muted }}>…</p>}
      {tour && <TourPhotos tour={tour} writer={writer} busy={busy} onChoose={choose} />}
    </div>
  );
  return bare ? body : <Section title={t("title")} testId="tour-cover-panel">{body}</Section>;
}
