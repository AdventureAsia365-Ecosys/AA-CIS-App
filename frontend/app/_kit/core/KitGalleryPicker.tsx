// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitGalleryPicker.tsx
// AA-1243 — the TourPicker's gallery entry (entry "tour-picker"; its open list is the state "tour-picker-open"): empty,
// picked, not accepted and disabled, and one inside a Drawer. Invented tours only. The demo search answers a term of two
// letters late, so a late answer can be seen to lose against a newer one, and "offline" fails every other time.
// Then the TourListPicker's entry ("tour-list").

import { useMemo, useRef, useState, type ReactNode } from "react";
import { Button } from "./Buttons";
import { Drawer } from "./Drawer";
import { Field } from "./FormControls";
import { TourListPicker } from "./TourListPicker";
import { TourPicker, type TourOption } from "./TourPicker";
import { GALLERY_PICKER_MESSAGES } from "./kitGalleryPicker.messages";
import { K, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

type EntryFrame = (p: { id: string; title: string; children: ReactNode }) => ReactNode;

const LATE_MS = 900;   // technical-constant: the late answer of the demo search

const GRID: React.CSSProperties = {
  display: "grid", gap: SPACE.lg, gridTemplateColumns: "repeat(auto-fit, minmax(min(260px, 100%), 1fr))", minWidth: 0,
  alignItems: "start",
};
const TEST_IDS = { box: "kit-gallery-tour-box", list: "kit-gallery-tour-list", status: "kit-gallery-tour-status",
  option: "kit-gallery-tour-option" };

/** One tour per case: every field, a price without a badge, a badge without a price, and the name alone. */
function useDemoTours(): TourOption[] {
  const t = useT(GALLERY_PICKER_MESSAGES);
  return useMemo(() => [
    { id: "lantern-valley", title: "Lantern Valley Walk", country: t("country"), length: t("days", 4), note: t("supplier"),
      fromPrice: { amount: "1240.00", currency: "USD" }, badge: { tone: "success", label: t("price") } },
    { id: "lantern-river", title: "Lantern River by Boat, the Long Way Round with Two Nights on the Island",
      country: t("country"), length: t("days", 6), fromPrice: { amount: "1980.50", currency: "EUR" } },
    { id: "island-lanes", title: "Island Lanes by Bicycle", length: t("days", 3), badge: { tone: "warning", label: t("noPrice") } },
    { id: "highland-tea", title: "Highland Tea" },
    { id: "misty-ridge", title: "Misty Ridge Cycle", country: t("country"), length: t("days", 5) },
  ], [t]);
}

function useDemoSearch(tours: TourOption[]) {
  const failed = useRef(false);
  return async (term: string) => {
    const words = term.toLowerCase();
    if (words.length === 2) await new Promise((done) => setTimeout(done, LATE_MS));
    if (words === "offline") {
      failed.current = !failed.current;
      if (failed.current) throw new Error("offline");
    }
    return tours.filter((x) => x.title.toLowerCase().includes(words));
  };
}

export function TourPickerEntry({ Entry }: { Entry: EntryFrame }) {
  const t = useT(GALLERY_PICKER_MESSAGES);
  const tours = useDemoTours();
  const search = useDemoSearch(tours);
  const [tour, setTour] = useState<TourOption | null>(null);
  const [picked, setPicked] = useState<TourOption | null>(tours[0]);
  const [drawer, setDrawer] = useState(false);
  const [inDrawer, setInDrawer] = useState<TourOption | null>(null);
  const shared = { search, minChars: 2, placeholder: t("placeholder") };
  return (
    <Entry id="tour-picker" title={t("entry")}>
      <div style={GRID}>
        <div data-kit-gallery-state="tour-picker-open" style={{ display: "grid", gap: SPACE.sm, minWidth: 0 }}>
          <Field label={t("label")} hint={t("hint")}>
            <TourPicker {...shared} value={tour} onChange={setTour} testIds={TEST_IDS} />
          </Field>
          <span data-testid="kit-gallery-tour-chosen" style={{ fontSize: TYPE.caption, color: K.muted }}>
            {t("chosen", tour?.id ?? t("nothing"))}
          </span>
        </div>
        <Field label={t("picked")}><TourPicker {...shared} value={picked} onChange={setPicked} /></Field>
        <Field label={t("error")} error={t("errorText")}>
          <TourPicker {...shared} value={null} onChange={() => {}} />
        </Field>
        <Field label={t("disabled")}><TourPicker {...shared} disabled value={tours[4]} onChange={() => {}} /></Field>
      </div>
      <div>
        <Button size="sm" variant="secondary" onClick={() => setDrawer(true)}>{t("openDrawer")}</Button>
      </div>
      <Drawer open={drawer} onClose={() => setDrawer(false)} title={t("drawerTitle")} testId="kit-gallery-tour-drawer">
        <Field label={t("label")}><TourPicker {...shared} value={inDrawer} onChange={setInDrawer} /></Field>
      </Drawer>
    </Entry>
  );
}

/** Entry "tour-list": two tours, one with a long name, and an id no tour is known for; and a list nobody may change. */
export function TourListEntry({ Entry }: { Entry: EntryFrame }) {
  const t = useT(GALLERY_PICKER_MESSAGES);
  const demo = useDemoTours();
  const search = useDemoSearch(demo);
  const [tours, setTours] = useState<Pick<TourOption, "id" | "title">[]>(() => [
    demo[0], demo[1], { id: "unknown", title: "00000000-0000-4000-8000-0000000000d9" },
  ]);
  const shared = { search, minChars: 2, placeholder: t("placeholder") };
  return (
    <Entry id="tour-list" title={t("listEntry")}>
      <div style={GRID}>
        <Field label={t("listLabel")}>
          <TourListPicker {...shared} tours={tours} onAdd={(tour) => setTours((all) => [...all, tour])}
            onRemove={(id) => setTours((all) => all.filter((x) => x.id !== id))}
            testIds={{ box: "kit-gallery-list-box", option: "kit-gallery-list-option", chips: "kit-gallery-list-chips" }} />
        </Field>
        <Field label={t("listDisabled")}>
          <TourListPicker {...shared} disabled tours={[demo[4]]} onAdd={() => {}} onRemove={() => {}} />
        </Field>
      </div>
    </Entry>
  );
}
