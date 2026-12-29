"use client";
// app/admin/_components/TourIdList.tsx
// AA-1243 — the kit TourListPicker for a page that keeps tour ids: a chip shows the tour's name, read from GET
// /admin/tour-options for the ids the page came with (a pasted list, a saved item) and from the pick for the others.
// While the names load, for an id that is not a UUID and for one no tour has, the chip shows the id.
//
//   <Field label="Tours"><TourIdList search={TOUR_SEARCH} ids={ids} onAdd={…} onRemove={…} /></Field>

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { askable, nameCalls, type TourName } from "@/lib/tourIds";
import { TourListPicker, apiGet, type TourListPickerProps } from "../../_kit";
import type { TOUR_SEARCH } from "./tourSearch";

type Names = Record<string, string>;

async function readNames(ids: string[], signal: AbortSignal): Promise<Names> {
  const answers = await Promise.all(nameCalls(ids).map((url) => apiGet<{ tours: TourName[] }>(url, { signal })));
  return Object.fromEntries(answers.flatMap((a) => a.tours).map((x) => [x.id, x.name]));
}

export function TourIdList({ search, ids, onAdd, onRemove, ...rest }: {
  /** TOUR_SEARCH (tour ids) or TOUR_KEY_SEARCH (catalogue keys): the kind of id the page keeps. */
  search: typeof TOUR_SEARCH;
  ids: readonly string[];
  onAdd: (id: string) => void;
  onRemove: (id: string) => void;
} & Pick<TourListPickerProps, "id" | "disabled" | "placeholder" | "testIds">) {
  const [picked, setPicked] = useState<Names>({});
  const unnamed = askable(ids).filter((id) => !(id in picked));
  const names = useQuery<Names>({
    queryKey: ["tour-options", unnamed],
    queryFn: ({ signal }) => readNames(unnamed, signal),
    enabled: unnamed.length > 0,
    staleTime: 60_000,
    placeholderData: (prev) => prev,   // a chip taken off never turns the others back into ids
  }).data;
  const nameOf = (id: string) => picked[id.toLowerCase()] ?? names?.[id.toLowerCase()] ?? id;
  return (
    <TourListPicker {...rest} {...search} tours={ids.map((id) => ({ id, title: nameOf(id) }))} onRemove={onRemove}
      onAdd={(tour) => {
        setPicked((p) => ({ ...p, [tour.id.toLowerCase()]: tour.title }));
        onAdd(tour.id);
      }} />
  );
}
