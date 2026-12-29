"use client";
// app/admin/ai-gateway/BatchTours.tsx — AA-1243: the tours of a batch (BatchesTab, Send a batch). Each tour is found by
// name; a list from a report is pasted under "Paste ids". Both write the one text of the draft, one tour id per line.

import { Field, SPACE, TYPE, Textarea, mono, useT } from "../../_kit";
import { parseTourIds } from "@/lib/aiGateway";
import { withId, withoutId } from "@/lib/tourIds";
import { TourIdList } from "../_components/TourIdList";
import { TOUR_SEARCH } from "../_components/tourSearch";
import { BATCHES } from "./batches.messages";

export function BatchTours({ text, onText, error, disabled }: {
  text: string; onText: (text: string) => void; error?: string; disabled: boolean;
}) {
  const t = useT(BATCHES);
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.sm }}>
      <Field label={t("fieldTours")} error={error} required>
        <TourIdList search={TOUR_SEARCH} ids={parseTourIds(text).ids} disabled={disabled} placeholder={t("toursPlaceholder")}
          onAdd={(id) => onText(withId(text, id))} onRemove={(id) => onText(withoutId(text, id, /[\s,;]+/))}
          testIds={{ box: "batch-tour-search", chips: "batch-tour-chips" }} />
      </Field>
      <details>
        <summary data-testid="batch-paste-ids" style={{ cursor: "pointer", fontSize: TYPE.small }}>{t("pasteIds")}</summary>
        <div style={{ marginTop: SPACE.sm }}>
          <Field label={t("fieldTourIds")} hint={t("toursHint")}>
            <Textarea value={text} rows={5} disabled={disabled} style={{ fontFamily: mono, fontSize: TYPE.caption }}
              onChange={(e) => onText(e.target.value)} data-testid="batch-send-tours" />
          </Field>
        </div>
      </details>
    </div>
  );
}
