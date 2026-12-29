// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/TourListPicker.tsx
// AA-1243 — a list of tours, each found by name: a TourPicker that is empty again after a pick, and under it one chip per
// chosen tour. A press on a chip takes the tour off the list.
//
//   <Field label="Tours">
//     <TourListPicker tours={tours} onAdd={(tour) => …} onRemove={(id) => …} search={searchTours} minChars={2} />
//   </Field>
//
// - The page owns the list and its order. A tour whose name it does not know has its id as the `title`.
// - Picking a tour that is already on the list changes nothing. The kit sets no limit: the page says "too many" with the
//   Field's `error`.

import { X } from "lucide-react";
import { useRef } from "react";
import { ChipButton } from "./Buttons";
import type { ComboboxTestIds } from "./Combobox";
import { TourPicker, type TourOption, type TourPickerProps } from "./TourPicker";
import { COMBOBOX_MESSAGES } from "./combobox.messages";
import { K, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

const CHIPS_MAX_PX = 240;   // technical-constant: a long list scrolls inside itself, layout only

export type TourListPickerProps<T extends TourOption = TourOption> =
  Omit<TourPickerProps<T>, "value" | "onChange" | "ref" | "testIds"> & {
    tours: readonly Pick<TourOption, "id" | "title">[];
    onAdd: (tour: T) => void;
    onRemove: (id: string) => void;
    testIds?: ComboboxTestIds & { chips?: string };
  };

export function TourListPicker<T extends TourOption = TourOption>({
  tours, onAdd, onRemove, testIds, ...picker
}: TourListPickerProps<T>) {
  const t = useT(COMBOBOX_MESSAGES);
  const box = useRef<HTMLInputElement>(null);
  const chips = useRef<HTMLSpanElement>(null);

  function add(tour: T | null) {
    if (tour && !tours.some((x) => x.id === tour.id)) onAdd(tour);
  }

  function remove(index: number) {
    // The pressed chip goes away: the focus moves to its neighbour, or to the box after the last one.
    const all = chips.current?.querySelectorAll("button");
    (all?.[index + 1] ?? all?.[index - 1] ?? box.current)?.focus();
    onRemove(tours[index].id);
  }

  return (
    <span data-kit-field="tour-list" style={{ display: "block", minWidth: 0 }}>
      <TourPicker<T> {...picker} ref={box} value={null} onChange={add} testIds={testIds} />
      {/* Always there, so a screen reader hears the new count. */}
      <span role="status" style={{ display: "block", fontSize: TYPE.caption, color: K.muted }}>
        {tours.length > 0 && <span style={{ display: "block", marginTop: SPACE.sm }}>{t("chosen", tours.length)}</span>}
      </span>
      {tours.length > 0 && (
        <span ref={chips} role="group" aria-label={t("chosen", tours.length)} data-testid={testIds?.chips} style={{
          display: "flex", flexWrap: "wrap", gap: SPACE.xs, padding: SPACE.xs, margin: `0 -${SPACE.xs}`,
          maxHeight: CHIPS_MAX_PX, overflowY: "auto",
        }}>
          {tours.map((tour, i) => (
            <ChipButton key={tour.id} size="sm" selected disabled={picker.disabled} title={t("remove")}
              onClick={() => remove(i)}
              style={{ whiteSpace: "normal", textAlign: "left", maxWidth: "100%", overflowWrap: "anywhere" }}>
              <span style={{ minWidth: 0 }}>{tour.title}</span>
              <X size={12} aria-hidden="true" style={{ flexShrink: 0 }} />
            </ChipButton>
          ))}
        </span>
      )}
    </span>
  );
}
