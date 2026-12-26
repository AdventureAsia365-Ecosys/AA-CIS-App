"use client";
// app/admin/tenant-qa/quality/SeedCell.tsx — AA-1309: the seed of a piece or a slate proposal in one table line; the
// whole of it (components SeedLine) is in the drawer.

import { Badge, K, SPACE, useT } from "../../../_kit";
import type { SeedInfo } from "../../_components/SeedLine";
import { W } from "./workspace.messages";

const oneLine: React.CSSProperties = { display: "block", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" };

/** What one line needs: all a slate row carries. */
export type SeedBrief = Pick<SeedInfo, "place" | "country" | "mismatch">;

/** Where it was written from: place and country, and whether that fits its subject (`topic`, on hover). */
export function SeedCell({ seed, topic }: { seed: SeedBrief | null | undefined; topic?: string | null }) {
  const w = useT(W);
  if (!seed) return <span style={{ color: K.muted }}>—</span>;
  const place = [seed.place, seed.country].filter(Boolean).join(", ") || w("noSeed");
  return (
    <span style={{ display: "flex", alignItems: "center", gap: SPACE.xs, maxWidth: 260, minWidth: 0 }}
      title={[topic, place].filter(Boolean).join(" · ")}>
      <span style={oneLine}>{place}</span>
      {seed.mismatch && <Badge tone="warning" dot={false}>{w("seedMismatch")}</Badge>}
    </span>
  );
}
