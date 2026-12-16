"use client";
// app/admin/photos/ReviewPicker.tsx — AA-1414: find a tour or a place by name in every country (Content › Photos › Review:
// "Another tour…", "Choose a place…"). A kit Drawer with one search field; a click on a result answers the card.
// API: GET /admin/photos/tours?q=, GET /admin/photos/destinations?q= (at most 50 rows, at least 2 letters).

import { useEffect, useRef, useState } from "react";
import { Button, Drawer, Field, Input, K, ListButton, SPACE, TYPE, useT } from "../../_kit";
import { RV } from "./ReviewPanel.messages";

export type Picked = { id: string; name: string; country_iso2?: string | null };
type Row = Picked & { country: string | null; duration?: string | null; supplier?: string | null };
type Found = { state: "idle" | "searching" | "ready" | "error"; rows: Row[] };

const SOURCE = {
  tour: { url: "tours", title: "pickTour", label: "searchTour" },
  place: { url: "destinations", title: "pickPlace", label: "searchPlace" },
} as const;
const TYPING_MS = 250;   // technical-constant: one read per pause in typing

/** The rows of the words typed, once typing pauses. A slow answer to older words is dropped. */
function useSearch(what: "tour" | "place", words: string): Found {
  const [found, setFound] = useState<Found>({ state: "idle", rows: [] });
  const q = words.trim();
  useEffect(() => {
    if (q.length < 2) return;
    let live = true;
    const timer = setTimeout(async () => {
      setFound((cur) => ({ ...cur, state: "searching" }));
      const { url } = SOURCE[what];
      const r = await fetch(`/api/admin/photos/${url}?${new URLSearchParams({ q })}`).catch(() => null);
      const body = r?.ok ? await r.json().catch(() => null) : null;
      if (live) setFound(body ? { state: "ready", rows: body[url] ?? [] } : { state: "error", rows: [] });
    }, TYPING_MS);
    return () => { live = false; clearTimeout(timer); };
  }, [what, q]);
  return q.length < 2 ? { state: "idle", rows: [] } : found;
}

function Results({ found, onPick }: { found: Found; onPick: (p: Picked) => void }) {
  const t = useT(RV);
  const note = { idle: t("searchHint"), searching: t("searching"), error: t("searchFailed"),
                 ready: found.rows.length ? "" : t("noResult") }[found.state];
  return (
    <div style={{ marginTop: SPACE.md }}>
      <div role="status" style={{ fontSize: TYPE.small, color: found.state === "error" ? K.danger : K.muted }}>{note}</div>
      {found.rows.map((r) => (
        <ListButton key={r.id} testId="photo-review-result" onClick={() => onPick({ id: r.id, name: r.name, country_iso2: r.country_iso2 })}>
          <span style={{ minWidth: 0 }}>
            <span style={{ fontWeight: 600 }}>{r.name}</span>
            <span style={{ display: "block", fontSize: TYPE.caption, color: K.muted }}>
              {[r.country, r.duration, r.supplier].filter(Boolean).join(" · ")}
            </span>
          </span>
        </ListButton>
      ))}
    </div>
  );
}

/** Open while `what` is set. The parent gives it a new `key` per card, so each opens empty. */
export function ReviewPicker({ what, onPick, onClose }: {
  what: "tour" | "place"; onPick: (p: Picked) => void; onClose: () => void;
}) {
  const t = useT(RV);
  const [words, setWords] = useState("");
  const field = useRef<HTMLInputElement | null>(null);
  const found = useSearch(what, words);
  return (
    <Drawer open onClose={onClose} title={t(SOURCE[what].title)} initialFocusRef={field} testId="photo-review-picker"
      footer={<Button onClick={onClose}>{t("cancel")}</Button>}>
      <Field label={t(SOURCE[what].label)}>
        <Input ref={field} type="search" value={words} onChange={(e) => setWords(e.target.value)} autoComplete="off" />
      </Field>
      <Results found={found} onPick={onPick} />
    </Drawer>
  );
}
