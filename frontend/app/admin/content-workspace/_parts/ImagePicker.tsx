"use client";
// app/admin/content-workspace/_parts/ImagePicker.tsx — AA-1181 (f): the images of a hand-made tour, picked from the
// AA photo library (GET /api/admin/content-workspace/photos: the synced AA photos CIS serves at /content/photos/<id>,
// with their credit), not uploaded. The cover is its own section; each day card holds up to "photos per day"
// (Platform › Settings) photos. A pick is part of the facts form and saves with it; once the tour is published the
// photos reach TripPlanner, agency catalogues and Booking through the same tour photo view as the Drive photos of a
// sheet tour. Kit controls only (ADR 0016).

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ImageIcon, Plus, X } from "lucide-react";
import { useEffect, useState } from "react";
import {
  Button, Checkbox, Field, IconButton, Input, K, Pressable, Section, apiGet, useT, type Translator, SPACE, TYPE,
} from "../../../_kit";
import {
  addPhoto, libraryNone, photoCaption, photoDistanceKm, photosUrl, type ImageOptions, type PhotoInfo,
} from "@/lib/contentWorkspace";
import { NoPhotosYet } from "../../photos/NoPhotosYet";
import { CW } from "../messages";
import { stack } from "./stack";

type T = Translator<typeof CW.en>;
const SEARCH_PAUSE_MS = 250;   // UI pacing of the search while typing (not a policy value)
const THUMB_H = 84;            // layout size of a thumbnail (not a policy value)

/** What the cover section and every day card share: the settings in force, the tour's country, and what is known
 *  about each photo id (the tour's picks from the API and the library results seen in this session). */
export interface PhotoCtx {
  options: ImageOptions | undefined;
  country: string;
  countryName: string;
  info: Record<string, PhotoInfo>;
  remember: (items: PhotoInfo[]) => void;
}

function useDebounced(value: string, ms: number): string {
  const [out, setOut] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setOut(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return out;
}

type LibraryResult = { available: boolean; items: PhotoInfo[]; limit: number };

function Thumb({ photo, alt, height = THUMB_H }: { photo: PhotoInfo | undefined; alt: string; height?: number }) {
  if (!photo || !photo.available) {
    return (
      <span style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", width: height * 1.5,
        height, borderRadius: 6, background: K.line2, color: K.amberDeep }}>
        <AlertTriangle size={16} aria-hidden />
      </span>
    );
  }
  // eslint-disable-next-line @next/next/no-img-element -- public redirect URL to the photos CDN, small thumbnails
  return <img src={photo.url_small} alt={alt} loading="lazy" style={{ width: height * 1.5, height, objectFit: "cover",
    borderRadius: 6, background: K.line2, display: "block" }} />;
}

/** One picked photo: the thumbnail, its caption (place + credit) and a remove button. */
function Picked({ id, ctx, readOnly, onRemove, t }: {
  id: string; ctx: PhotoCtx; readOnly: boolean; onRemove: () => void; t: T;
}) {
  const photo = ctx.info[id];
  const caption = photoCaption(photo, t("credit"));
  const gone = photo !== undefined && !photo.available;
  return (
    <div data-testid="cw-photo" style={{ position: "relative", display: "grid", gap: SPACE.xs, width: THUMB_H * 1.5 }}>
      <Thumb photo={photo} alt={caption || id} />
      {!readOnly && (
        <span style={{ position: "absolute", top: 4, right: 4 }}>
          <IconButton size="xs" variant="overlay" round tone="danger" label={t("photoRemove", caption || id)}
            onClick={onRemove}><X size={12} /></IconButton>
        </span>
      )}
      <span style={{ fontSize: TYPE.caption, color: gone ? K.amberDeep : K.muted, overflowWrap: "anywhere" }}>
        {gone ? t("photoUnavailable") : caption}
      </span>
    </div>
  );
}

function useLibrary(ctx: PhotoCtx, places: readonly string[]) {
  const [q, setQ] = useState("");
  const [onlyCountry, setOnlyCountry] = useState(!!ctx.country);
  const dq = useDebounced(q.trim(), SEARCH_PAUSE_MS);
  const country = onlyCountry ? ctx.country : "";
  const lib = useQuery({
    queryKey: ["content-workspace-photos", dq, country, places.join("|"), ctx.country], retry: false,
    staleTime: 60_000,
    queryFn: () => apiGet<LibraryResult>(photosUrl(dq, country, places, ctx.country)),
  });
  const { remember } = ctx;
  useEffect(() => { if (lib.data?.items.length) remember(lib.data.items); }, [lib.data, remember]);
  const down = lib.isError || lib.data?.available === false;
  const items = lib.data?.items ?? [];
  const none = libraryNone({ known: !down && !lib.isFetching, items: items.length, country, query: dq });
  return { q, setQ, onlyCountry, setOnlyCountry, items, down, none };
}

/** The grid of library photos; a photo already picked is dimmed and cannot be picked again. */
function LibraryGrid({ items, picked, onPick, t }: {
  items: PhotoInfo[]; picked: readonly string[]; onPick: (p: PhotoInfo) => void; t: T;
}) {
  return (
    <>
      <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("libResults")}</span>
      <div aria-live="polite" style={{ display: "grid", gap: SPACE.sm,
        gridTemplateColumns: `repeat(auto-fill, minmax(${THUMB_H * 1.5}px, 1fr))` }}>
        {items.map((p) => {
          const km = photoDistanceKm(p);
          const caption = [photoCaption(p, t("credit")), km === null ? "" : t("libKm", km)].filter(Boolean).join(" · ");
          const already = picked.includes(p.id);
          return (
            <Pressable key={p.id} disabled={already} onClick={() => onPick(p)} aria-pressed={already}
              aria-label={caption || p.id} style={{ display: "grid", gap: SPACE.xs, opacity: already ? 0.5 : 1 }}>
              <Thumb photo={p} alt={caption || p.id} />
              <span style={{ fontSize: TYPE.caption, color: K.ink3, overflowWrap: "anywhere" }}>
                {already ? `${caption} (${t("libPicked")})` : caption}
              </span>
            </Pressable>
          );
        })}
      </div>
    </>
  );
}

/** The photo library: a search, "only this country" (on when the tour has one), and a grid of photos to click. */
function Library({ ctx, places, picked, onPick, onClose, t }: {
  ctx: PhotoCtx; places: readonly string[]; picked: readonly string[]; onPick: (p: PhotoInfo) => void;
  onClose: () => void; t: T;
}) {
  const lib = useLibrary(ctx, places);
  const note: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, margin: 0 };
  return (
    <div data-testid="cw-photo-library" style={{ border: `1px solid ${K.line}`, borderRadius: 8, padding: SPACE.sm,
      background: K.panel, ...stack(8) }}>
      <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
        <Input value={lib.q} placeholder={t("libSearch")} aria-label={t("libSearch")} style={{ flex: 1, minWidth: 160 }}
          onChange={(e) => lib.setQ(e.target.value)} />
        {ctx.country && (
          <Checkbox label={t("libOnlyCountry", ctx.countryName || ctx.country)} checked={lib.onlyCountry}
            onChange={(e) => lib.setOnlyCountry(e.target.checked)} />
        )}
        <Button size="sm" variant="ghost" onClick={onClose}>{t("libClose")}</Button>
      </div>
      <p style={note}>{t("libNote")}</p>
      {lib.down && <p style={note}>{t("libDown")}</p>}
      {lib.none === "country" && <NoPhotosYet country={ctx.countryName || ctx.country} />}
      {lib.none === "search" && <p style={note}>{t("libNone")}</p>}
      {!lib.down && lib.items.length > 0 && <LibraryGrid items={lib.items} picked={picked} onPick={onPick} t={t} />}
    </div>
  );
}

/** The "open the library" button, or the library itself once opened; nothing when read-only. */
function LibraryToggle({ readOnly, open, setOpen, label, dashed, disabled, children }: {
  readOnly: boolean; open: boolean; setOpen: (v: boolean) => void; label: React.ReactNode; dashed?: boolean;
  disabled?: boolean; children: React.ReactNode;
}) {
  if (readOnly) return null;
  if (open) return <>{children}</>;
  return (
    <div>
      <Button size="sm" variant={dashed ? "dashed" : "secondary"} disabled={disabled} onClick={() => setOpen(true)}>
        {label}
      </Button>
    </div>
  );
}

/** The cover image section of the facts form. */
export function CoverImage({ value, onChange, readOnly, ctx, places }: {
  value: string; onChange: (id: string) => void; readOnly: boolean; ctx: PhotoCtx; places: readonly string[];
}) {
  const t = useT(CW);
  const [open, setOpen] = useState(false);
  return (
    <Section title={t("images")} description={t("imagesDesc")} testId="cw-images">
      <Field label={t("cover")} as="div" required={ctx.options?.cover_required === true}>
        <div style={stack(8)}>
          {value ? (
            <Picked id={value} ctx={ctx} readOnly={readOnly} onRemove={() => onChange("")} t={t} />
          ) : (
            <span style={{ display: "inline-flex", gap: SPACE.xs, alignItems: "center", fontSize: TYPE.small, color: K.muted }}>
              <ImageIcon size={14} aria-hidden /> {t("coverNone")}
            </span>
          )}
          <LibraryToggle readOnly={readOnly} open={open} setOpen={setOpen}
            label={value ? t("coverChange") : t("coverChoose")}>
            <Library ctx={ctx} places={places} picked={value ? [value] : []} t={t} onClose={() => setOpen(false)}
              onPick={(p) => { onChange(p.id); setOpen(false); }} />
          </LibraryToggle>
        </div>
      </Field>
    </Section>
  );
}

/** The photos of one day card (up to the "photos per day" setting), in gallery order. */
export function DayPhotos({ photos, places, onChange, readOnly, ctx }: {
  photos: string[]; places: readonly string[]; onChange: (photos: string[]) => void; readOnly: boolean;
  ctx: PhotoCtx;
}) {
  const t = useT(CW);
  const [open, setOpen] = useState(false);
  const max = ctx.options?.max_day_photos ?? 0;
  const full = max > 0 && photos.length >= max;
  const pick = (p: PhotoInfo) => {
    const next = addPhoto(photos, p.id, max);
    onChange(next);
    if (max > 0 && next.length >= max) setOpen(false);
  };
  return (
    <Field label={t("dayPhotos", photos.length, max)} as="div" hint={full ? t("dayPhotosFull", max) : undefined}>
      <div style={stack(8)}>
        <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
          {photos.map((id) => (
            <Picked key={id} id={id} ctx={ctx} readOnly={readOnly} t={t}
              onRemove={() => onChange(photos.filter((x) => x !== id))} />
          ))}
        </div>
        <LibraryToggle readOnly={readOnly} open={open} setOpen={setOpen} dashed disabled={full}
          label={<><Plus size={13} /> {t("dayPhotosAdd")}</>}>
          <Library ctx={ctx} places={places} picked={photos} t={t} onClose={() => setOpen(false)} onPick={pick} />
        </LibraryToggle>
      </div>
    </Field>
  );
}
