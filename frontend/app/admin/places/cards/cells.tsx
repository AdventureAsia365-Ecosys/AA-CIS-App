"use client";
// app/admin/places/cards/cells.tsx — AA-1314: what both views of the Place cards page show of a card: the place, the
// facts the reviewer judges, and the status in words.

import { Badge, K, SPACE, TYPE } from "../../../_kit";
import { useCodeText } from "../../_components/useCodeText";
import type { PlaceCard } from "./shared";
import { CARD_STATUS } from "./messages";

const caption: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted };

type Named = { display_name: string | null; locality: string | null; region: string | null; country: string | null };

export function PlaceCell({ card }: { card: Named }) {
  return <div><b>{card.display_name}</b><div style={caption}>{[card.locality, card.region, card.country].filter(Boolean).join(", ")}</div></div>;
}

export function FactsCell({ card }: { card: Pick<PlaceCard, "naming_note" | "facts"> }) {
  return (
    <div style={{ fontSize: TYPE.caption, maxWidth: 460 }}>
      {card.naming_note && <div style={{ color: K.muted, marginBottom: SPACE["2xs"] }}>{card.naming_note}</div>}
      {/* An API from before the sample sent facts (the minutes between two deploys) sends none. */}
      {(card.facts ?? []).map((f, i) => <div key={i}>• {f.text} <span style={caption}>({f.kind || "what_it_is"})</span></div>)}
    </div>
  );
}

const TONE: Record<string, "success" | "danger"> = { verified: "success", rejected: "danger" };

export function StatusBadge({ status }: { status: string | null }) {
  const text = useCodeText(CARD_STATUS);
  return <Badge tone={TONE[status ?? ""] ?? "neutral"} dot={false}>{text(status)}</Badge>;
}
