"use client";
// app/admin/tenants/_components/Tenant360Commercial.tsx — AA-1116 (option B), inside Tenant 360 › Subscription:
//   * Billing details (bill-to, billing currency, founding offer) and the terms of each subscription (billed monthly or
//     yearly, an agreed price per billed unit (per seat on a per-seat plan) with an optional end, "lock today's list
//     price");
//   * Quote: the lines, the offer in force and the monthly / yearly totals in the tenant's currency.
// AA-1191: only the enabled currencies show (Platform › Settings › Enabled currencies, USD only by default): a currency
// picker with one choice is hidden, a saved currency that is not enabled shows as the USD it is billed in.
// Writes need tenant.write (admin); the API re-checks it and audits every change. All values come from the API: prices
// from Plans & add-ons, the offers and lengths from Platform › Settings. There is no retail add-on (no custom-domain
// add-on, no AI pack): an AI top-up is an override on this tab.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  formatMoney, Badge, Button, CurrencySelect, DataTable, Drawer, Field, Input, K, Section, Select, useT, useToast, useUnsavedClose,
  type ColumnDef, type Translator, SPACE, TYPE, DateField,
} from "../../../_kit";
import { draftChanged } from "@/lib/draftChanged";
import {
  agreedStart, billingDetailsKey, billingDetailsPath, currencyEnabled, currencyOptions, quoteKey, quotePath,
  sendJson, subscriptionTermsPath, termsBody, type BillingDetails, type QuoteLine, type QuoteSubscription, type TenantQuote,
} from "@/lib/tenantPlans";
import { T360_COMMERCIAL } from "./commercial.messages";

const small = { fontSize: TYPE.caption, color: K.muted, margin: 0 } as const;
const grid = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 200px), 1fr))", gap: SPACE.md };
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function Tenant360Commercial({ tenantId, canWrite }: { tenantId: string; canWrite: boolean }) {
  return (
    <div data-testid="tenant360-commercial" style={{ display: "grid", gap: SPACE.lg }}>
      <Billing tenantId={tenantId} canWrite={canWrite} />
      <Quote tenantId={tenantId} />
    </div>
  );
}

function useRefresh(tenantId: string) {
  const qc = useQueryClient();
  return () => {
    for (const key of [billingDetailsKey(tenantId), quoteKey(tenantId),
                       ["tenant360", tenantId, "subscription"]]) void qc.invalidateQueries({ queryKey: key });
  };
}

function Billing({ tenantId, canWrite }: { tenantId: string; canWrite: boolean }) {
  const t = useT(T360_COMMERCIAL);
  const q = useQuery({ queryKey: billingDetailsKey(tenantId),
                       queryFn: () => sendJson<BillingDetails>(billingDetailsPath(tenantId), "GET") });
  const quoteQ = useQuery({ queryKey: quoteKey(tenantId), queryFn: () => sendJson<TenantQuote>(quotePath(tenantId), "GET") });
  const [editing, setEditing] = useState(false);
  const [terms, setTerms] = useState<QuoteSubscription | null>(null);
  const d = q.data;
  const rows = billingRows(d, t);
  const termCols = termColumns(t, d?.enabled_currencies);
  return (
    <Section title={t("billingTitle")} description={t("billingHint")} testId="tenant360-billing-details"
      actions={canWrite && d ? <Button size="sm" variant="secondary" onClick={() => setEditing(true)}>{t("edit")}</Button>
        : undefined}>
      <dl style={{ ...grid, margin: 0 }}>
        {rows.map(([label, value]) => (
          <div key={label}><dt style={small}>{label}</dt><dd style={{ margin: 0, color: K.ink, overflowWrap: "anywhere" }}>
            {value}</dd></div>
        ))}
      </dl>
      <div style={{ marginTop: SPACE.md, fontSize: TYPE.small, fontWeight: 600, color: K.ink }}>{t("termsTitle")}</div>
      <DataTable<QuoteSubscription> tableId={`tenant-terms-${tenantId}`} data={quoteQ.data?.subscriptions ?? []}
        columns={termCols} getRowId={(r) => r.product} paginate={false} compact tableMinWidth={560}
        emptyTitle={t("none")} onRowClick={canWrite ? (r) => setTerms(r) : undefined} />
      {editing && d && <BillingDrawer tenantId={tenantId} details={d} onClose={() => setEditing(false)} />}
      {terms && <TermsDrawer tenantId={tenantId} sub={terms} details={d} onClose={() => setTerms(null)} />}
    </Section>
  );
}

type CT = Translator<typeof T360_COMMERCIAL.en>;

function billingRows(d: BillingDetails | undefined, t: CT): [string, string][] {
  if (!d) return [];
  const rows: [string, string | null][] = [
    [t("fieldLegal"), d.legal_entity_name], [t("fieldTaxId"), d.tax_id], [t("fieldEmail"), d.billing_email],
    [t("fieldAddress"), d.billing_address], [t("fieldCountry"), d.billing_country],
    [t("fieldCurrency"), d.billing_currency_hidden ? t("currencyHidden", d.billing_currency) : d.billing_currency],
    [t("fieldFoundingFrom"), d.founding_offer_from], [t("fieldFoundingUntil"), d.founding_offer_until],
  ];
  return rows.map(([label, value]) => [label, value ?? t("none")]);
}

function termColumns(t: CT, enabled?: string[]): ColumnDef<QuoteSubscription, unknown>[] {
  const agreed = (s: QuoteSubscription) => {
    if (s.agreed_price_monthly == null) return t("none");
    const c = s.agreed_currency ?? "USD";
    return currencyEnabled(c, enabled) ? formatMoney(s.agreed_price_monthly, c) : t("agreedHidden");
  };
  return [
    { accessorKey: "product", header: t("colProduct"), cell: (c) => c.row.original.plan_key },
    { id: "interval", header: t("colInterval"), cell: (c) => t(`interval_${c.row.original.billing_interval}`) },
    { id: "agreed", header: t("colAgreed"), cell: (c) => agreed(c.row.original) },
    { id: "until", header: t("colUntil"), cell: (c) => c.row.original.agreed_until ?? t("none") },
  ];
}

function BillingDrawer({ tenantId, details, onClose }: { tenantId: string; details: BillingDetails;
                                                          onClose: () => void }) {
  const t = useT(T360_COMMERCIAL);
  const toast = useToast();
  const refresh = useRefresh(tenantId);
  const [start] = useState({
    legal_entity_name: details.legal_entity_name ?? "", tax_id: details.tax_id ?? "",
    billing_email: details.billing_email ?? "", billing_address: details.billing_address ?? "",
    billing_country: details.billing_country ?? "", billing_currency: details.billing_currency,
    founding_offer_from: details.founding_offer_from ?? "", founding_offer_until: details.founding_offer_until ?? "",
  });
  const [f, setF] = useState(start);
  const set = (k: keyof typeof f, v: string) => setF((x) => ({ ...x, [k]: v }));
  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, string | null> = {};
      for (const k of ["legal_entity_name", "tax_id", "billing_email", "billing_address", "billing_country"] as const) {
        body[k] = f[k].trim() || null;
      }
      if (f.billing_currency !== details.billing_currency) body.billing_currency = f.billing_currency;
      if (f.founding_offer_from !== (details.founding_offer_from ?? "")
          || f.founding_offer_until !== (details.founding_offer_until ?? "")) {
        body.founding_offer_from = f.founding_offer_from || null;
        if (f.founding_offer_until) body.founding_offer_until = f.founding_offer_until;
      }
      return sendJson(billingDetailsPath(tenantId), "PUT", body);
    },
    onSuccess: () => { toast.success(t("saved")); refresh(); onClose(); },
    onError: (e) => toast.error(t("failed", errText(e))),
  });
  const { ifClean, unsavedDialog } = useUnsavedClose(draftChanged(f, start), { saving: save.isPending });
  const close = () => ifClean(onClose);
  const text = (k: keyof typeof f, label: string, max: number) => (
    <Field label={label}><Input value={f[k]} maxLength={max} onChange={(e) => set(k, e.target.value)} /></Field>
  );
  return (
    <Drawer open onClose={close} width={560} title={t("billingTitle")}
      footer={<span style={{ display: "inline-flex", gap: SPACE.sm }}>
        <Button variant="ghost" onClick={close}>{t("close")}</Button>
        <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate()}>{t("save")}</Button>
      </span>}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
        {text("legal_entity_name", t("fieldLegal"), 300)}
        {text("tax_id", t("fieldTaxId"), 64)}
        {text("billing_email", t("fieldEmail"), 254)}
        {text("billing_address", t("fieldAddress"), 1000)}
        <div style={grid}>
          {text("billing_country", t("fieldCountry"), 2)}
          <CurrencyPicker label={t("fieldCurrency")} value={f.billing_currency}
            onChange={(v) => set("billing_currency", v)} enabled={details.enabled_currencies} />
        </div>
        <div style={grid}>
          <Field label={t("fieldFoundingFrom")} hint={t("fieldFoundingHint")}>
            <DateField value={f.founding_offer_from} onChange={(v) => set("founding_offer_from", v)} />
          </Field>
          <Field label={t("fieldFoundingUntil")}>
            <DateField value={f.founding_offer_until}
              onChange={(v) => set("founding_offer_until", v)} />
          </Field>
        </div>
      </div>
      {unsavedDialog}
    </Drawer>
  );
}

function TermsDrawer({ tenantId, sub, details, onClose }: { tenantId: string; sub: QuoteSubscription;
                                                            details?: BillingDetails; onClose: () => void }) {
  const t = useT(T360_COMMERCIAL);
  const toast = useToast();
  const refresh = useRefresh(tenantId);
  const [startInterval] = useState(sub.billing_interval);
  const [interval, setInterval_] = useState(startInterval);
  // AA-1191: an agreed price in a currency that is not enabled is not shown (and not applied); it is sent back only
  // when staff type a new price (lib/tenantPlans.ts agreedStart / termsBody)
  const [start] = useState(() => agreedStart(sub, details));
  const [price, setPrice] = useState(start.price);
  const [cur, setCur] = useState(start.cur);
  const [until, setUntil] = useState(start.until);
  const send = useMutation({
    mutationFn: (lock: boolean) => sendJson(subscriptionTermsPath(tenantId, sub.product), "PUT",
      termsBody(interval, start, { price, cur, until }, lock)),
    onSuccess: () => { toast.success(t("saved")); refresh(); onClose(); },
    onError: (e) => toast.error(t("failed", errText(e))),
  });
  // Locking sets today's list price and sends no agreed price: with a typed one on the screen it would drop it.
  const typedPrice = draftChanged({ price, cur, until }, { price: start.price, cur: start.cur, until: start.until });
  const { ifClean, unsavedDialog } = useUnsavedClose(typedPrice || interval !== startInterval, { saving: send.isPending });
  const close = () => ifClean(onClose);
  return (
    <Drawer open onClose={close} width={480} title={t("termsDrawerTitle", sub.plan_key)}
      footer={<span style={{ display: "inline-flex", gap: SPACE.sm, flexWrap: "wrap" }}>
        <Button variant="ghost" onClick={close}>{t("close")}</Button>
        <Button variant="secondary" disabled={send.isPending || typedPrice} onClick={() => send.mutate(true)}>{t("lock")}</Button>
        <Button variant="primary" disabled={send.isPending} onClick={() => send.mutate(false)}>{t("save")}</Button>
      </span>}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
        <Field label={t("fieldInterval")}>
          <Select value={interval} onChange={(e) => setInterval_(e.target.value as "month" | "year")}
            options={[{ value: "month", label: t("interval_month") }, { value: "year", label: t("interval_year") }]} />
        </Field>
        <div style={grid}>
          <Field label={t("fieldAgreed")} hint={t("fieldAgreedHint")}>
            <Input inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} />
          </Field>
          <CurrencyPicker label={t("fieldAgreedCurrency")} value={cur} onChange={setCur}
            enabled={details?.enabled_currencies} />
        </div>
        <Field label={t("fieldAgreedUntil")}>
          <DateField value={until} onChange={setUntil} />
        </Field>
        {start.hidden && <p style={small}>{t("agreedHidden")}</p>}
        <p style={small}>{typedPrice ? t("lockUnsaved") : t("lockHint")}</p>
      </div>
      {unsavedDialog}
    </Drawer>
  );
}

/** AA-1191: a currency picker of the enabled currencies only; hidden while there is no choice (USD only).
 *  AA-1219: the kit CurrencySelect (a stored value that is not enabled stays shown as "not enabled"). */
function CurrencyPicker({ label, value, onChange, enabled }: {
  label: string; value: string; onChange: (v: string) => void; enabled?: string[];
}) {
  if (currencyOptions(enabled).length < 2) return null;
  return (
    <Field label={label}>
      <CurrencySelect value={value} onChange={(e) => onChange(e.target.value)} enabled={enabled} />
    </Field>
  );
}

function Quote({ tenantId }: { tenantId: string }) {
  const t = useT(T360_COMMERCIAL);
  const q = useQuery({ queryKey: quoteKey(tenantId), queryFn: () => sendJson<TenantQuote>(quotePath(tenantId), "GET") });
  const d = q.data;
  const c = d?.currency ?? "USD";
  const cols: ColumnDef<QuoteLine, unknown>[] = [
    { id: "line", header: t("colLine"), cell: (x) => {
      const r = x.row.original;
      const extra = r.extra_seats && r.extra_seats > 0 && r.extra_seat_price != null
        ? t("extraSeats", r.extra_seats, formatMoney(r.extra_seat_price, c)) : null;
      const tags = [r.trialing && t("trial"), r.agreed && t("agreed"), r.price_missing && t("priceMissing"), extra]
        .filter(Boolean).join(" · ");
      return <span>{r.name}{r.quantity > 1 ? ` × ${r.quantity}` : ""}
        {tags && <span style={{ fontSize: TYPE.caption, color: K.muted }}> ({tags})</span>}</span>;
    } },
    { id: "amount", header: t("colAmount"), cell: (x) => formatMoney(x.row.original.amount, c) },
    { id: "discount", header: t("colDiscount"), cell: (x) => Number(x.row.original.discount) > 0
      ? `− ${formatMoney(x.row.original.discount, c)}` : t("none") },
  ];
  const line = (label: string, value: string, strong = false) => (
    <div style={{ display: "flex", justifyContent: "space-between", gap: SPACE.md, fontWeight: strong ? 600 : 400,
      color: K.ink }}><span>{label}</span><span>{value}</span></div>
  );
  return (
    <Section title={t("quoteTitle")} description={t("quoteHint")} testId="tenant360-quote">
      <DataTable<QuoteLine> tableId={`tenant-quote-${tenantId}`} data={d?.lines ?? []} columns={cols}
        getRowId={(r) => `${r.kind}:${r.plan_key}`} loading={q.isLoading} paginate={false} compact tableMinWidth={480}
        emptyTitle={t("none")} />
      {d && (
        <div style={{ display: "grid", gap: SPACE.xs, marginTop: SPACE.sm, maxWidth: 420, marginLeft: "auto" }}>
          {line(t("subtotal"), formatMoney(d.subtotal, c))}
          {d.discount_kind && line(t(`discount_${d.discount_kind}`, d.discount_pct), `− ${formatMoney(d.discount, c)}`)}
          {d.pilot_free && <Badge tone="info">{t("pilotFree")}</Badge>}
          {d.launch_free && <Badge tone="info">{t("launchFree")}</Badge>}
          {line(t("monthly"), formatMoney(d.monthly_total, c), true)}
          {line(t("annual", d.annual_paid_months), formatMoney(d.annual_total, c))}
          {d.reference && <p style={small}>{t("reference", formatMoney(d.reference.monthly_total, d.reference.currency))}</p>}
        </div>
      )}
    </Section>
  );
}
