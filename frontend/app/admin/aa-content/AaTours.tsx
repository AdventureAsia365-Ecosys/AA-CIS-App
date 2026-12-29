"use client";
// app/admin/aa-content/AaTours.tsx — AA-1243: the tours one AA content item belongs to (AaContentEditor), found by name.
// The item keeps the catalogue key of a tour (raw_tours.source_key: the CRM matches on it), never its tour id. An id an
// older item holds stays on the list as it is, by name when a tour has it.

import type { ReactNode } from "react";
import { Field, useT } from "../../_kit";
import { parseTours } from "@/lib/aaContent";
import { withId, withoutId } from "@/lib/tourIds";
import { TourIdList } from "../_components/TourIdList";
import { TOUR_KEY_SEARCH } from "../_components/tourSearch";
import { AC } from "./messages";

export function AaTours({ id, text, onText, editable, error }: {
  id: string; text: string; onText: (text: string) => void; editable: boolean; error: ReactNode;
}) {
  const t = useT(AC);
  return (
    <Field label={t("tours")} error={error} hint={t("toursHint")}>
      <TourIdList id={id} search={TOUR_KEY_SEARCH} ids={parseTours(text).map((x) => x.source_id)} disabled={!editable}
        placeholder={t("toursPlaceholder")}
        onAdd={(key) => onText(withId(text, key))} onRemove={(key) => onText(withoutId(text, key, /\r?\n/))}
        testIds={{ box: `${id}-search`, chips: `${id}-chips` }} />
    </Field>
  );
}
