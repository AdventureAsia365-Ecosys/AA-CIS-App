"use client";
// app/admin/content-workspace/_parts/FactsForm.tsx — AA-1148: the facts sections of the hand-made tour editor:
// Basics (name, country, AA supplier, summary, nights, group, type, languages, best time), Day by day (one card per
// day: title, places, meals, overnight, description; move, duplicate, remove) and the included / not included lists.
// Controlled: the parent owns the form and saves it (TourWorkspaceEditor.tsx). Kit controls only (ADR 0016).
// AA-1181: picking a supplier fills the empty country from its Booking record and shows the record (g); the places of
// a day card are picked from the catalog (PlacePicker.tsx, c); the cover and each day's photos come from the photo
// library (ImagePicker.tsx, f).

import { ArrowDown, ArrowUp, Copy, Plus, Trash2, X } from "lucide-react";
import { useState } from "react";
import {
  Badge, Button, Checkbox, ChipButton, Field, Input, K, Section, Select, Textarea, useLang, useT, type Translator, SPACE, TYPE,
} from "../../../_kit";
import {
  MEALS, addItems, duplicateDay, emptyDay, moveDay, splitItems, supplierPrefill, supplierRecord, tourTypeChoices,
  usualNights, type DayForm, type FactsForm, type Options, type Supplier,
} from "@/lib/contentWorkspace";
import { CW } from "../messages";
import { CoverImage, DayPhotos, type PhotoCtx } from "./ImagePicker";
import { PlacePicker, type PlaceCtx } from "./PlacePicker";
import { stack } from "./stack";

type T = Translator<typeof CW.en>;
type SetForm = (patch: Partial<FactsForm>) => void;

// The one-click items and the tour types are admin data (Platform > Settings, CIS 478), read from the options.
export function FactsForm({ form, set, options, suppliers, supplierQuery, setSupplierQuery, readOnly,
  tourTypeLabel, linkedSupplier, placeCtx, photoCtx }: {
  form: FactsForm; set: SetForm; options: Options | undefined; suppliers: Supplier[] | null; supplierQuery: string;
  setSupplierQuery: (q: string) => void; readOnly: boolean; tourTypeLabel?: string | null;
  linkedSupplier: Supplier | null; placeCtx: PlaceCtx; photoCtx: PhotoCtx;
}) {
  const t = useT(CW);
  const allPlaces = form.days.flatMap((d) => d.places);
  return (
    <div style={stack(16)}>
      <Basics form={form} set={set} options={options} suppliers={suppliers} supplierQuery={supplierQuery}
        setSupplierQuery={setSupplierQuery} readOnly={readOnly} t={t} tourTypeLabel={tourTypeLabel}
        linkedSupplier={linkedSupplier} />
      <CoverImage value={form.cover_photo} onChange={(cover_photo) => set({ cover_photo })} readOnly={readOnly}
        ctx={photoCtx} places={allPlaces} />
      <Days form={form} set={set} maxDays={options?.limits.max_days ?? 0} readOnly={readOnly} t={t}
        placeCtx={placeCtx} photoCtx={photoCtx} />
      <ItemList title={t("included")} items={form.inclusions} quick={options?.quick_inclusions ?? []} readOnly={readOnly} t={t}
        testId="cw-included" onChange={(inclusions) => set({ inclusions })} />
      <ItemList title={t("excluded")} items={form.exclusions} quick={options?.quick_exclusions ?? []} readOnly={readOnly} t={t}
        testId="cw-excluded" onChange={(exclusions) => set({ exclusions })} />
    </div>
  );
}

function supplierLabel(s: Supplier, t: T): string {
  const tags = [s.code, s.country_code, s.categories.includes("dmc") ? t("dmc") : null,
    s.status === "pending" ? t("pending") : null].filter(Boolean);
  return `${s.company_name ?? s.id}${tags.length ? ` (${tags.join(", ")})` : ""}`;
}

/** The Booking supplier record of the chosen supplier (contract supply.supplier.v1: identity only), read-only. */
function SupplierCard({ supplier, t }: { supplier: Supplier; t: T }) {
  const row = (label: string, value: React.ReactNode) => (
    <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
      <span style={{ color: K.muted, minWidth: 90 }}>{label}</span><span style={{ color: K.ink }}>{value}</span>
    </div>
  );
  const cats = supplier.categories.map((c) => {
    const key = `cat_${c}`;
    return key in CW.en ? t(key as "cat_hotel") : c;
  });
  const statusKey = `sup_${supplier.status}`;
  return (
    <div data-testid="cw-supplier-record" style={{ border: `1px solid ${K.line}`, borderRadius: 8, padding: `${SPACE.sm} ${SPACE.sm}`,
      background: K.panel, fontSize: TYPE.caption, display: "grid", gap: SPACE.xs, minWidth: 0 }}>
      <strong style={{ color: K.ink3, fontSize: TYPE.caption }}>{t("supplierRecord")}</strong>
      {supplier.company_name && <span style={{ color: K.ink, overflowWrap: "anywhere" }}>{supplier.company_name}</span>}
      {supplier.code && row(t("supplierCode"), supplier.code)}
      {cats.length > 0 && row(t("supplierCategories"), cats.join(", "))}
      {supplier.country_code && row(t("supplierCountry"), supplier.country_code)}
      {row(t("supplierStatus"), statusKey in CW.en ? t(statusKey as "sup_active") : supplier.status)}
    </div>
  );
}

function SupplierField({ value, onChange, suppliers, query, setQuery, readOnly, t, record, note }: {
  value: string; onChange: (id: string) => void; suppliers: Supplier[] | null; query: string;
  setQuery: (q: string) => void; readOnly: boolean; t: T; record: Supplier | null; note: string | null;
}) {
  const down = suppliers === null;
  const options = (suppliers ?? []).map((s) => ({ value: s.id, label: supplierLabel(s, t) }));
  if (value && !options.some((o) => o.value === value)) options.unshift({ value, label: value });
  return (
    <Field label={t("supplier")} required hint={down ? t("suppliersDown") : t("supplierHint")}>
      <div style={stack(6)}>
        {!readOnly && !down && (
          <Input value={query} placeholder={t("supplierSearch")} aria-label={t("supplierSearch")}
            onChange={(e) => setQuery(e.target.value)} style={{ width: "100%" }} />
        )}
        <Select value={value} disabled={readOnly || down} placeholder={t("chooseSupplier")} options={options}
          onChange={(e) => onChange(e.target.value)} style={{ width: "100%" }} />
        {note && <span role="status" style={{ fontSize: TYPE.caption, color: K.ink3 }}>{note}</span>}
        {record && <SupplierCard supplier={record} t={t} />}
      </div>
    </Field>
  );
}

function NightsField({ value, days, readOnly, t, onChange }: {
  value: string; days: number; readOnly: boolean; t: T; onChange: (v: string) => void;
}) {
  return (
    <Field label={t("nights")} required hint={days ? t("nightsHint", days) : undefined}>
      <Input inputMode="numeric" value={value} disabled={readOnly} maxLength={3} style={{ width: "100%" }}
        placeholder={days ? String(usualNights(days)) : ""} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}

/** Picking a supplier fills the empty country from its Booking record and says so (AA-1181 g). */
function useSupplierPick(form: FactsForm, set: SetForm, options: Options | undefined, suppliers: Supplier[] | null,
  t: T) {
  const [note, setNote] = useState<string | null>(null);
  const countries = options?.countries ?? [];
  const pick = (id: string) => {
    const { patch, filled } = supplierPrefill(form, id, suppliers ?? [], countries);
    set(patch);
    const name = countries.find((c) => c.iso2 === patch.country)?.name ?? patch.country ?? "";
    setNote(filled.includes("country") ? t("supplierPrefilled", name) : null);
  };
  return { note, pick };
}

function Basics({ form, set, options, suppliers, supplierQuery, setSupplierQuery, readOnly, t, tourTypeLabel,
  linkedSupplier }: {
  form: FactsForm; set: SetForm; options: Options | undefined; suppliers: Supplier[] | null; supplierQuery: string;
  setSupplierQuery: (q: string) => void; readOnly: boolean; t: T; tourTypeLabel?: string | null;
  linkedSupplier: Supplier | null;
}) {
  const lang = useLang();
  const supplierPick = useSupplierPick(form, set, options, suppliers, t);
  const days = form.days.length;
  const types = tourTypeChoices(options?.tour_types ?? [], form.tour_type, tourTypeLabel, lang);
  const grid2: React.CSSProperties = {
    display: "grid", gap: SPACE.md, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 220px), 1fr))",
  };
  return (
    <Section title={t("basics")} description={t("basicsDesc")} testId="cw-basics">
      <div style={stack(12)}>
        <Field label={t("name")} required>
          <Input value={form.name} maxLength={200} disabled={readOnly} onChange={(e) => set({ name: e.target.value })}
            style={{ width: "100%" }} />
        </Field>
        <div style={grid2}>
          <Field label={t("country")} required>
            <Select value={form.country} disabled={readOnly} placeholder={t("chooseCountry")} style={{ width: "100%" }}
              options={(options?.countries ?? []).map((c) => ({ value: c.iso2, label: c.name }))}
              onChange={(e) => set({ country: e.target.value })} />
          </Field>
          <SupplierField value={form.supplier_id} onChange={supplierPick.pick} suppliers={suppliers}
            query={supplierQuery} setQuery={setSupplierQuery} readOnly={readOnly} t={t} note={supplierPick.note}
            record={supplierRecord(form.supplier_id, suppliers, linkedSupplier)} />
        </div>
        <Field label={t("summary")}>
          <Textarea value={form.summary} rows={3} maxLength={2000} disabled={readOnly} style={{ width: "100%" }}
            onChange={(e) => set({ summary: e.target.value })} />
        </Field>
        <div style={grid2}>
          <NightsField value={form.nights} days={days} readOnly={readOnly} t={t} onChange={(nights) => set({ nights })} />
          <Field label={t("tourType")}>
            <Select value={form.tour_type} disabled={readOnly} style={{ width: "100%" }}
              options={[{ value: "", label: t("tourTypeNone") }, ...types]}
              onChange={(e) => set({ tour_type: e.target.value })} />
          </Field>
          <Field label={t("groupMin")}>
            <Input inputMode="numeric" value={form.group_min} disabled={readOnly} maxLength={3}
              style={{ width: "100%" }} onChange={(e) => set({ group_min: e.target.value })} />
          </Field>
          <Field label={t("groupMax")}>
            <Input inputMode="numeric" value={form.group_max} disabled={readOnly} maxLength={3}
              style={{ width: "100%" }} onChange={(e) => set({ group_max: e.target.value })} />
          </Field>
        </div>
        <div style={grid2}>
          <Field label={t("languages")}>
            <Input value={form.guide_languages.join(", ")} disabled={readOnly} style={{ width: "100%" }}
              onChange={(e) => set({ guide_languages: splitItems(e.target.value) })} />
          </Field>
          <Field label={t("bestTime")}>
            <Input value={form.best_time_to_go} maxLength={500} disabled={readOnly} style={{ width: "100%" }}
              onChange={(e) => set({ best_time_to_go: e.target.value })} />
          </Field>
        </div>
      </div>
    </Section>
  );
}

function Days({ form, set, maxDays, readOnly, t, placeCtx, photoCtx }: {
  form: FactsForm; set: SetForm; maxDays: number; readOnly: boolean; t: T; placeCtx: PlaceCtx; photoCtx: PhotoCtx;
}) {
  const setDay = (i: number, patch: Partial<DayForm>) =>
    set({ days: form.days.map((d, j) => (j === i ? { ...d, ...patch } : d)) });
  const full = maxDays > 0 && form.days.length >= maxDays;
  return (
    <Section title={t("days")} description={t("daysDesc", maxDays)} testId="cw-days">
      <div style={stack(12)}>
        {form.days.map((d, i) => (
          <DayCard key={i} n={i + 1} day={d} last={i === form.days.length - 1} readOnly={readOnly} t={t}
            placeCtx={placeCtx} photoCtx={photoCtx}
            onChange={(patch) => setDay(i, patch)}
            onMove={(to) => set({ days: moveDay(form.days, i, to) })}
            onDuplicate={full ? undefined : () => set({ days: duplicateDay(form.days, i) })}
            onRemove={() => set({ days: form.days.filter((_, j) => j !== i) })} />
        ))}
        {!readOnly && (
          <div>
            <Button variant="dashed" size="sm" disabled={full} onClick={() => set({ days: [...form.days, emptyDay()] })}>
              <Plus size={13} /> {t("addDay")}
            </Button>
          </div>
        )}
      </div>
    </Section>
  );
}

function DayCard({ n, day, last, readOnly, t, placeCtx, photoCtx, onChange, onMove, onDuplicate, onRemove }: {
  n: number; day: DayForm; last: boolean; readOnly: boolean; t: T; placeCtx: PlaceCtx; photoCtx: PhotoCtx;
  onChange: (p: Partial<DayForm>) => void; onMove: (to: number) => void; onDuplicate?: () => void;
  onRemove: () => void;
}) {
  return (
    <div data-testid={`cw-day-${n}`} style={{ border: `1px solid ${K.line}`, borderRadius: 10, padding: SPACE.md,
      background: K.card, display: "grid", gap: SPACE.sm, minWidth: 0 }}>
      <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
        <strong style={{ color: K.ink }}>{t("day", n)}</strong>
        {!readOnly && (
          <span style={{ marginLeft: "auto", display: "inline-flex", gap: SPACE.xs, flexWrap: "wrap" }}>
            <Button size="sm" variant="ghost" disabled={n === 1} onClick={() => onMove(n - 2)} aria-label={t("moveUp")}>
              <ArrowUp size={13} />
            </Button>
            <Button size="sm" variant="ghost" disabled={last} onClick={() => onMove(n)} aria-label={t("moveDown")}>
              <ArrowDown size={13} />
            </Button>
            <Button size="sm" variant="ghost" disabled={!onDuplicate} onClick={onDuplicate} aria-label={t("duplicate")}>
              <Copy size={13} />
            </Button>
            <Button size="sm" variant="ghost" onClick={onRemove} aria-label={t("remove")}><Trash2 size={13} /></Button>
          </span>
        )}
      </div>
      <Field label={t("dayTitle")} required>
        <Input value={day.title} maxLength={200} disabled={readOnly} style={{ width: "100%" }}
          onChange={(e) => onChange({ title: e.target.value })} />
      </Field>
      <PlacePicker places={day.places} readOnly={readOnly} ctx={placeCtx}
        onChange={(places) => onChange({ places })} />
      <Field label={t("meals")} as="div">
        <div style={{ display: "flex", gap: SPACE.md, flexWrap: "wrap" }}>
          {MEALS.map((m) => (
            <Checkbox key={m} label={t(`meal_${m}` as const)} checked={day.meals.includes(m)} disabled={readOnly}
              onChange={(e) => onChange({ meals: e.target.checked ? MEALS.filter((x) => x === m || day.meals.includes(x))
                : day.meals.filter((x) => x !== m) })} />
          ))}
        </div>
      </Field>
      <Field label={t("overnight")}>
        <Input value={day.overnight} maxLength={200} disabled={readOnly} style={{ width: "100%" }}
          onChange={(e) => onChange({ overnight: e.target.value })} />
      </Field>
      <Field label={t("dayDescription")} required>
        <Textarea value={day.description} rows={3} maxLength={4000} disabled={readOnly} style={{ width: "100%" }}
          onChange={(e) => onChange({ description: e.target.value })} />
      </Field>
      <DayPhotos photos={day.photos} places={day.places} readOnly={readOnly} ctx={photoCtx}
        onChange={(photos) => onChange({ photos })} />
    </div>
  );
}

function ItemList({ title, items, quick, readOnly, t, testId, onChange }: {
  title: string; items: string[]; quick: string[]; readOnly: boolean; t: T; testId: string;
  onChange: (items: string[]) => void;
}) {
  const [text, setText] = useState("");
  const add = () => {
    const more = splitItems(text);
    if (more.length) onChange(addItems(items, more));
    setText("");
  };
  const lower = new Set(items.map((x) => x.toLowerCase()));
  const offers = quick.filter((q) => !lower.has(q.toLowerCase()));
  return (
    <Section title={title} testId={testId} actions={<Badge tone="neutral" dot={false}>{items.length}</Badge>}>
      <div style={stack(8)}>
        <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap" }}>
          {items.map((x) => (
            <ChipButton key={x} size="sm" selected disabled={readOnly} aria-label={t("removeItem", x)}
              onClick={() => onChange(items.filter((y) => y !== x))}>
              {x}{!readOnly && <X size={11} />}
            </ChipButton>
          ))}
        </div>
        {!readOnly && (
          <>
            <div style={{ display: "flex", gap: SPACE.xs }}>
              <Input value={text} placeholder={t("addItems")} aria-label={`${title}: ${t("addItems")}`}
                style={{ flex: 1, minWidth: 0 }} onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} onBlur={add} />
              <Button size="sm" onClick={add}>{t("addPlace")}</Button>
            </div>
            {offers.length > 0 && (
              <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap", alignItems: "center" }}>
                <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("quickPick")}:</span>
                {offers.map((q) => (
                  <ChipButton key={q} size="sm" selected={false} onClick={() => onChange(addItems(items, [q]))}>
                    <Plus size={11} /> {q}
                  </ChipButton>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </Section>
  );
}
