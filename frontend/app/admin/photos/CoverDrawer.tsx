"use client";
// app/admin/photos/CoverDrawer.tsx — AA-1435: the cover picker of one tour in a drawer (Content › Photos: a row of the
// Tours tab, "Choose cover" on a Review folder card linked to a tour). The picker saves at once and offers Undo.

import { Drawer } from "../../_kit";
import { TourCoverPicker } from "../_components/TourCoverPicker";

export type CoverTour = { id: string; name: string };

export function CoverDrawer({ tour, onClose }: { tour: CoverTour | null; onClose: () => void }) {
  return (
    <Drawer open={!!tour} onClose={onClose} title={tour?.name ?? ""} width={560} testId="photos-cover-drawer">
      {tour && <TourCoverPicker key={tour.id} tourId={tour.id} bare />}
    </Drawer>
  );
}
