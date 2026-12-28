"use client";
// app/admin/content-workspace/_parts/PlacePicker.tsx — AA-1181 (c): the places of a day card are picked from the
// catalog (GET /api/admin/content-workspace/places, shared.destinations), not typed. A search lists catalog places
// (at most the "places listed per search" setting) under their country, the tour's country first (other countries stay
// offered for a tour that crosses a border), each with a badge: place, area or route (AA-1314); a click adds the catalog name. A place outside the catalog can still be typed while the
// setting "allow places outside the catalog" is on (or while the catalog cannot be read): it is marked on the card and
// listed as a hint in "Before you publish". Kit controls only (ADR 0016).

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Plus, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge, Button, ChipButton, Field, Input, K, apiGet, useT, type Translator, TYPE, SPACE } from "../../../_kit";
import {
  addItems, exactPlace, groupPlaces, isTypedPlace, placeKey, placesUrl, type CatalogPlace, type PlaceMarks,
  type PlacePickerOptions,
} from "@/lib/contentWorkspace";
import { CW } from "../messages";
import { stack } from "./stack";

type T = Translator<typeof CW.en>;
const SEARCH_PAUSE_MS = 250;   // UI pacing of the search while typing (not a policy value)

/** What every day card's picker shares: the settings in force, the tour's country, and what is known about each place
 *  (picked or typed in this session; typed according to the API's required list). */
export interface PlaceCtx {
  picker: PlacePickerOptions | undefined;
  country: string;
  marks: PlaceMarks;
  serverTyped: ReadonlySet<string>;
  mark: (name: string, kind: "catalog" | "typed") => void;
}

function useDebounced(value: string, ms: number): string {
  const [out, setOut] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setOut(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return out;
}

type SearchResult = { available: boolean; items: CatalogPlace[]; limit: number };

function usePlaceSearch(q: string, country: string) {
  const dq = useDebounced(q.trim(), SEARCH_PAUSE_MS);
  return useQuery({
    queryKey: ["content-workspace-places", dq, country], enabled: dq.length > 0, retry: false, staleTime: 60_000,
    queryFn: () => apiGet<SearchResult>(placesUrl(dq, country)),
  });
}

export function PlacePicker({ places, onChange, readOnly, ctx }: {
  places: string[]; onChange: (places: string[]) => void; readOnly: boolean; ctx: PlaceCtx;
}) {
  const t = useT(CW);
  const [q, setQ] = useState("");
  const search = usePlaceSearch(q, ctx.country);
  const down = search.isError || search.data?.available === false;
  const typedOk = down || ctx.picker?.typed_allowed !== false;
  const results = search.data?.items ?? [];
  const add = (name: string, kind: "catalog" | "typed") => {
    onChange(addItems(places, [name]));
    ctx.mark(name, kind);
    setQ("");
  };
  const onEnter = () => {
    const exact = exactPlace(q, results);
    if (exact) add(exact.name, "catalog");
    else if (typedOk && q.trim()) add(q.trim(), "typed");
  };
  const anyTyped = places.some((p) => isTypedPlace(p, ctx.marks, ctx.serverTyped));
  return (
    <Field label={t("places")} required as="div" hint={anyTyped ? t("typedHint") : undefined}>
      <PlaceChips places={places} readOnly={readOnly} ctx={ctx} t={t}
        onRemove={(p) => onChange(places.filter((x) => x !== p))} />
      {!readOnly && (
        <div style={stack(6)}>
          <Input value={q} placeholder={t("placeSearch")} aria-label={t("placeSearch")} style={{ width: "100%" }}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); onEnter(); } }} />
          {q.trim() && (
            <Results q={q.trim()} results={results} country={ctx.country} places={places} down={down} typedOk={typedOk}
              loading={search.isFetching} t={t} onAdd={add} />
          )}
        </div>
      )}
    </Field>
  );
}

function PlaceChips({ places, readOnly, ctx, t, onRemove }: {
  places: string[]; readOnly: boolean; ctx: PlaceCtx; t: T; onRemove: (p: string) => void;
}) {
  if (!places.length) return null;
  return (
    <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap", marginBottom: SPACE.xs }}>
      {places.map((p) => {
        const typed = isTypedPlace(p, ctx.marks, ctx.serverTyped);
        const label = typed ? `${p} (${t("typedPlace")})` : p;
        return (
          <ChipButton key={p} size="sm" selected disabled={readOnly} aria-label={t("removeItem", label)}
            title={typed ? t("typedPlace") : undefined} onClick={() => onRemove(p)}>
            {typed && <AlertTriangle size={11} color={K.amberDeep} aria-hidden />}
            {p}{!readOnly && <X size={11} />}
          </ChipButton>
        );
      })}
    </div>
  );
}

const KIND_LABEL = { place: "kind_place", area: "kind_area", route: "kind_route" } as const;

/** The results by country, each with what it is: place, area or route. */
function Offers({ offers, country, t, onAdd }: {
  offers: CatalogPlace[]; country: string; t: T; onAdd: (name: string, kind: "catalog" | "typed") => void;
}) {
  return (
    <div data-testid="place-offers" style={stack(6)}>
      <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("placeResults")}:</span>
      {groupPlaces(offers, country).map((g) => {
        const name = g.country ?? t("placeCountryUnknown");
        return (
          <div key={g.key} role="group" aria-label={name} style={stack(4)}>
            <span style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.ink3 }}>{name}</span>
            <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap" }}>
              {g.items.map((r) => (
                <ChipButton key={r.id} size="sm" selected={false} onClick={() => onAdd(r.name, "catalog")}>
                  <Plus size={11} /> {r.name}
                  <Badge dot={false} tone={r.kind === "route" ? "warning" : "neutral"}>{t(KIND_LABEL[r.kind ?? "place"])}</Badge>
                </ChipButton>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function Results({ q, results, country, places, down, typedOk, loading, t, onAdd }: {
  q: string; results: CatalogPlace[]; country: string; places: string[]; down: boolean; typedOk: boolean; loading: boolean; t: T;
  onAdd: (name: string, kind: "catalog" | "typed") => void;
}) {
  const have = new Set(places.map(placeKey));
  const offers = results.filter((r) => !have.has(placeKey(r.name)));
  const exact = exactPlace(q, results);
  const note: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, margin: 0 };
  return (
    <div style={stack(6)} aria-live="polite">
      {down && <p style={note}>{t("placesDown")}</p>}
      {!down && offers.length > 0 && <Offers offers={offers} country={country} t={t} onAdd={onAdd} />}
      {!down && !loading && results.length === 0 && <p style={note}>{t("placeNone")}</p>}
      {!exact && (typedOk ? (
        <div><Button size="sm" variant="ghost" onClick={() => onAdd(q, "typed")}>{t("addTyped", q)}</Button></div>
      ) : (!loading && <p style={note}>{t("typedOnly")}</p>))}
    </div>
  );
}
