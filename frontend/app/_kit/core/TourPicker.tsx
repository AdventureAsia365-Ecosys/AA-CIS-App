// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/TourPicker.tsx
// AA-1243 — pick a tour by name: the kit Combobox with one look for a tour in every app.
//
//   <Field label="Tour"><TourPicker value={tour} onChange={setTour} search={searchTours} minChars={2} /></Field>
//
// The app gives the search and every word of an option; the kit calls no API. A field the app leaves out draws nothing,
// so an unknown price is never shown as 0. `note` is for staff pages only (a supplier name): an agency page leaves it out.
// An internal quality score has no place here.

import { Badge, type Tone } from "./Badge";
import { Combobox, type ComboboxProps } from "./Combobox";
import { Money } from "./Money";
import { COMBOBOX_MESSAGES } from "./combobox.messages";
import { K, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

export type TourOption = {
  id: string;
  title: string;
  country?: string | null;
  /** In the reader's words: "5 days". */
  length?: string | null;
  fromPrice?: { amount: string | number; currency: string } | null;
  badge?: { tone: Tone; label: string } | null;
  /** Staff pages only: the supplier. */
  note?: string | null;
};

export type TourPickerProps<T extends TourOption = TourOption> =
  Omit<ComboboxProps<T>, "getKey" | "getLabel" | "renderOption"> & {
    /** Facts that arrive after the search answered (a price label read apart): applied each time a row is drawn. */
    describe?: (tour: T) => TourOption;
  };

const tourKey = (tour: TourOption) => tour.id;
const tourTitle = (tour: TourOption) => tour.title;
const tourRow = (tour: TourOption) => <TourRow tour={tour} />;

export function TourPicker<T extends TourOption = TourOption>({ describe, ...box }: TourPickerProps<T>) {
  const row = describe ? (tour: T) => tourRow(describe(tour)) : tourRow;
  return <Combobox<T> {...box} getKey={tourKey} getLabel={tourTitle} renderOption={row} />;
}

function TourRow({ tour }: { tour: TourOption }) {
  const t = useT(COMBOBOX_MESSAGES);
  const facts = [tour.country, tour.length, tour.note].filter(Boolean).join(" · ");
  return (
    <span style={{ display: "grid", gap: SPACE["2xs"] }}>
      <span style={{ fontWeight: 500 }}>{tour.title}</span>
      {(facts || tour.fromPrice || tour.badge) && (
        <span style={{
          display: "flex", flexWrap: "wrap", alignItems: "center", gap: `${SPACE["2xs"]} ${SPACE.sm}`, fontSize: TYPE.caption,
          color: K.muted,
        }}>
          {facts && <span>{facts}</span>}
          {tour.fromPrice && <span>{t("fromPrice")} <Money {...tour.fromPrice} /></span>}
          {tour.badge && <Badge tone={tour.badge.tone}>{tour.badge.label}</Badge>}
        </span>
      )}
    </span>
  );
}
