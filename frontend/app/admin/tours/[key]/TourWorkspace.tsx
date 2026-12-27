"use client";
// app/admin/tours/[key]/TourWorkspace.tsx — AA-1436 slice 1: the tour workspace (one page per tour, design
// option B of AA-1417): summary, missing data, days, places, photos, prices, supplier and history from ONE read
// (backend GET /admin/tour-workspace/{key}, api/services/tour_workspace.py). The missing-data list uses the Data
// coverage report's own rules (api/services/data_coverage/tour.py). Each Edit / Open button goes to the
// existing editor of that part (lib/tourWorkspace.ts editLink), whose route keeps its own POLICY and approval routing.
// AA-1304 (slice 5): History & approvals starts with the version that waits for review and its decision (HeldReview.tsx).
// Who: lib/rbac.ts PAGE_RULES /admin/tours (content.read), re-checked by the backend. No polling (S240).

import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import type { ReactNode } from "react";
import {
  ApiError,
  Badge,
  Button,
  Callout,
  DateText,
  EmptyState,
  FONT_MONO,
  K,
  KitLink,
  Money,
  PageFrame,
  PageHeader,
  SPACE,
  Section,
  Spinner,
  ToastProvider,
  TYPE,
  apiGet,
  useAdminIdentity,
  useT,
} from "../../../_kit";
import { can } from "@/lib/rbac";
import {
  dayLabel, editLink, gapCount, itemTone, placesByDay, sortedItems, stateTone, workspaceApi,
  type MissingItem, type Part, type Section as WsSection, type Workspace,
} from "@/lib/tourWorkspace";
import { HeldReview } from "./HeldReview";
import { TW } from "./messages";

type T = ReturnType<typeof useT<typeof TW.en>>;

const STATE_LABEL = { live: "stateLive", paused: "statePaused", not_published: "stateNotPublished",
  retired: "stateRetired" } as const;
const KIND_LABEL = { must: "kindMust", backlog: "kindBacklog", info: "kindInfo", na: "kindNa" } as const;
const GRID = { display: "grid", gap: SPACE.lg, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 320px), 1fr))" };

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div style={{ minWidth: 0 }}>
      <div style={{ fontSize: TYPE.caption, color: K.muted }}>{label}</div>
      <div style={{ fontSize: TYPE.body, color: K.ink, overflowWrap: "anywhere" }}>{children ?? "—"}</div>
    </div>
  );
}

function EditButton({ section, w, t }: { section: WsSection; w: Workspace; t: T }) {
  const role = useAdminIdentity().role;
  const link = editLink(section, w, role);
  if (!link) return null;
  return (
    <KitLink href={link.href} style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.accentDeep }}>
      {link.write ? t("edit") : t("open")}
    </KitLink>
  );
}

function PartState({ part, t, children }: { part: Part; t: T; children: ReactNode }) {
  if (part.available) return <>{children}</>;
  return (
    <div style={{ fontSize: TYPE.body, color: K.muted }}>
      {part.reason === "hidden" ? t("hiddenPart") : t("unavailable")}
    </div>
  );
}

function MissingRow({ item, t }: { item: MissingItem; t: T }) {
  const kind = item.status === "na" ? "na" : item.status === "info" ? "info" : item.kind;
  return (
    <li style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm, padding: `${SPACE.xs} 0`,
      borderBottom: `1px solid ${K.line}` }}>
      <Badge tone={itemTone(item)}>{t(KIND_LABEL[kind])}</Badge>
      <span style={{ fontSize: TYPE.body, color: K.ink, flex: "1 1 200px", minWidth: 0 }}>
        {item.label}{item.reason ? ` (${item.reason})` : ""}
      </span>
      {item.drill && (
        <KitLink href={item.drill} style={{ fontSize: TYPE.caption, color: K.accentDeep }}>{t("fix")}</KitLink>
      )}
    </li>
  );
}

function MissingSection({ w, t }: { w: Workspace; t: T }) {
  const role = useAdminIdentity().role;
  const m = w.missing;
  const items = sortedItems(m.items);
  const report = can(role, "ops.read")
    ? <KitLink href="/admin/data-coverage" style={{ fontSize: TYPE.caption, color: K.accentDeep }}>{t("openReport")}</KitLink>
    : null;
  return (
    <Section title={t("missingTitle")} description={t("missingDescription")} actions={report} testId="tw-missing">
      <PartState part={m} t={t}>
        {m.live === false && <Callout tone="info">{t("missingNotLive")}</Callout>}
        {items.length === 0
          ? <div style={{ fontSize: TYPE.body, color: K.muted }}>{t("missingNone")}</div>
          : (
            <>
              <div style={{ marginBottom: SPACE.sm }}><Badge tone={gapCount(items) ? "warning" : "success"}>
                {t("missingCount", gapCount(items))}</Badge></div>
              <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
                {items.map((i) => <MissingRow key={i.id} item={i} t={t} />)}
              </ul>
            </>
          )}
      </PartState>
    </Section>
  );
}

function SummarySection({ w, t }: { w: Workspace; t: T }) {
  const s = w.summary;
  return (
    <Section title={t("summaryTitle")} actions={<EditButton section="summary" w={w} t={t} />} testId="tw-summary">
      <div style={{ ...GRID, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 160px), 1fr))" }}>
        <Field label={t("country")}>{s.country}</Field>
        <Field label={t("duration")}>{s.duration}</Field>
        <Field label={t("groupSize")}>{s.group_size}</Field>
        <Field label={t("bestTime")}>{s.best_time_to_go}</Field>
        <Field label={t("sku")}>{s.sku}</Field>
        <Field label={t("published")}>{s.published_at ? <DateText value={s.published_at} /> : null}</Field>
        <Field label={t("quality")}>{s.quality_score != null ? s.quality_score.toFixed(1) : null}</Field>
        <Field label={t("lifecycle")}>{s.lifecycle_stage}</Field>
        <Field label={t("catalogKey")}><span style={{ fontFamily: FONT_MONO, fontSize: TYPE.caption }}>{s.catalog_key}</span></Field>
      </div>
    </Section>
  );
}

function DaysSection({ w, t }: { w: Workspace; t: T }) {
  const d = w.days;
  const places = new Map(placesByDay(w.places.items).map((p) => [p.day, p.names]));
  return (
    <Section title={t("daysTitle")} description={d.source === "source" ? t("daysFromSource") : undefined}
      actions={<EditButton section="days" w={w} t={t} />} testId="tw-days">
      {d.days.length === 0
        ? <div style={{ fontSize: TYPE.body, color: K.muted }}>{t("daysNone")}</div>
        : (
          <ol style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {d.days.map((day) => (
              <li key={`${day.day}-${day.last_day}`} style={{ padding: `${SPACE.xs} 0`, borderBottom: `1px solid ${K.line}` }}>
                <div style={{ fontSize: TYPE.body, color: K.ink }}>
                  <strong>{t("day")} {dayLabel(day)}</strong> — {day.title}
                </div>
                {(places.get(day.day) ?? []).length > 0 && (
                  <div style={{ fontSize: TYPE.caption, color: K.muted, overflowWrap: "anywhere" }}>
                    {(places.get(day.day) ?? []).join(" · ")}
                  </div>
                )}
              </li>
            ))}
          </ol>
        )}
    </Section>
  );
}

function PlacesSection({ w, t }: { w: Workspace; t: T }) {
  const p = w.places;
  return (
    <Section title={t("placesTitle")} actions={<EditButton section="places" w={w} t={t} />} testId="tw-places">
      <PartState part={p} t={t}>
        {!p.count
          ? <div style={{ fontSize: TYPE.body, color: K.muted }}>{t("placesNone")}</div>
          : (
            <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm }}>
              <Badge tone="neutral">{t("placesCount", p.count)}</Badge>
              {p.build_status && <Badge tone={p.build_status === "ok" ? "success" : "warning"}>
                {t("placesBuild")}: {p.build_status}</Badge>}
              {!!p.unlinked && <Badge tone="warning">{t("placesUnlinked", p.unlinked)}</Badge>}
              {!!p.without_card && <Badge tone="info">{t("placesNoCard", p.without_card)}</Badge>}
            </div>
          )}
        {p.capped && <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE.xs }}>{t("placesCapped")}</div>}
      </PartState>
    </Section>
  );
}

function PhotosSection({ w, t }: { w: Workspace; t: T }) {
  const p = w.photos;
  return (
    <Section title={t("photosTitle")} actions={<EditButton section="photos" w={w} t={t} />} testId="tw-photos">
      <PartState part={p} t={t}>
        {!p.count
          ? <div style={{ fontSize: TYPE.body, color: K.muted }}>{t("photosNone")}</div>
          : (
            <>
              <div style={{ marginBottom: SPACE.sm }}><Badge tone="neutral">{t("photosCount", p.count)}</Badge></div>
              <div style={{ display: "grid", gap: SPACE.sm, gridTemplateColumns: "repeat(auto-fill, minmax(96px, 1fr))" }}>
                {(p.items ?? []).slice(0, 12).map((ph) => (
                  <figure key={ph.photo_id} style={{ margin: 0, minWidth: 0 }}>
                    {ph.url_small
                      // eslint-disable-next-line @next/next/no-img-element -- public redirect URL, small thumbnails
                      ? <img src={ph.url_small} alt={ph.place_label ?? ph.file_name ?? ""} loading="lazy"
                        style={{ width: "100%", aspectRatio: "4 / 3", objectFit: "cover", borderRadius: 6,
                          border: ph.chosen ? `2px solid ${K.accent}` : `1px solid ${K.line}` }} />
                      : <div style={{ aspectRatio: "4 / 3", background: K.line, borderRadius: 6 }} />}
                    {ph.chosen && <figcaption style={{ fontSize: TYPE.caption, color: K.muted }}>{t("photosChosen")}</figcaption>}
                  </figure>
                ))}
              </div>
            </>
          )}
      </PartState>
    </Section>
  );
}

function ReferencePrice({ w, t }: { w: Workspace; t: T }) {
  const ref = w.prices.reference;
  const statusKey = ref.status ? (`refStatus_${ref.status}` as const) : null;
  return (
    <PartState part={ref} t={t}>
      {ref.saved ? <Money amount={ref.saved.amount} currency={ref.saved.currency} /> : null}
      {statusKey && statusKey in TW.en && (
        <div><Badge tone={ref.status === "confirmed" ? "success" : "warning"}>
          {t(statusKey as keyof typeof TW.en & `refStatus_${string}`)}</Badge></div>
      )}
    </PartState>
  );
}

function PricesSection({ w, t }: { w: Workspace; t: T }) {
  const { reference: ref, from_price: from, booking } = w.prices;
  return (
    <Section title={t("pricesTitle")} actions={<EditButton section="prices" w={w} t={t} />} testId="tw-prices">
      <div style={{ ...GRID, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 200px), 1fr))" }}>
        <Field label={t("refPrice")}><ReferencePrice w={w} t={t} /></Field>
        <Field label={t("fromPrice")}>
          {from ? <Money amount={from.amount} currency={from.currency} /> : t("noFromPrice")}
        </Field>
        <Field label={t("tripPlans")}>
          {booking.available ? t("tripPlansValue", booking.plans ?? 0, booking.sellable ?? 0) : t("unavailable")}
        </Field>
        {ref.available && ref.price_raw && <Field label={t("sourceText")}>{ref.price_raw}</Field>}
      </div>
    </Section>
  );
}

function SupplierSection({ w, t }: { w: Workspace; t: T }) {
  const s = w.supplier;
  const tenants = w.channels.available ? w.channels.tenants : undefined;
  return (
    <Section title={t("supplierTitle")} actions={<EditButton section="supplier" w={w} t={t} />} testId="tw-supplier">
      <PartState part={s} t={t}>
        <div style={{ ...GRID, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 200px), 1fr))" }}>
          <Field label={t("supplierTitle")}>
            {s.supplier ? <>{s.supplier.company_name ?? s.supplier.id} <Badge tone={s.supplier.status === "active"
              ? "success" : "warning"}>{s.supplier.status}</Badge></> : t("supplierNone")}
          </Field>
          <Field label={t("providerText")}>{s.provider_text}</Field>
          {tenants && <Field label={t("agencies")}>{String(tenants.count ?? 0)}</Field>}
        </div>
      </PartState>
    </Section>
  );
}

/** The anchor of History & approvals (the header's "Waiting for review" link). */
const HISTORY_ID = "history-approvals";

function HistorySection({ w, t, tourKey }: { w: Workspace; t: T; tourKey: string }) {
  const h = w.history;
  const list = (rows: { key: string; text: string; at: string | null }[]) =>
    rows.length === 0
      ? <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("historyNone")}</div>
      : (
        <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {rows.map((r) => (
            <li key={r.key} style={{ fontSize: TYPE.caption, color: K.ink, padding: `${SPACE["2xs"]} 0` }}>
              {r.at ? <DateText value={r.at} /> : null} {r.text}
            </li>
          ))}
        </ul>
      );
  return (
    <Section title={t("historyTitle")} actions={<EditButton section="history" w={w} t={t} />} testId="tw-history">
      <HeldReview w={w} tourKey={tourKey} />
      <PartState part={h} t={t}>
        <div style={{ ...GRID, gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 220px), 1fr))" }}>
          <Field label={t("versions")}>{list((h.versions ?? []).map((v) => ({ key: v.id, at: v.created_at,
            text: `v${v.version_num} ${v.status}${v.origin ? ` (${v.origin})` : ""}` })))}</Field>
          <Field label={t("reviews")}>{list((h.reviews ?? []).map((r) => ({ key: r.id, at: r.created_at,
            text: r.review_status })))}</Field>
          <Field label={t("lifecycleEvents")}>{list((h.lifecycle ?? []).map((e, i) => ({ key: `${e.occurred_at}-${i}`,
            at: e.occurred_at, text: `${e.event}: ${e.reason}` })))}</Field>
        </div>
      </PartState>
    </Section>
  );
}

/** The tour's state, and the way to the version that waits for review. */
function HeaderBadges({ w, t }: { w: Workspace; t: T }) {
  const s = w.summary;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs }}>
      <Badge tone={stateTone(s.state)}>{t(STATE_LABEL[s.state])}</Badge>
      {s.locked && <Badge tone="warning">{t("locked")}</Badge>}
      {s.entry_origin === "manual" && <Badge tone="info">{t("handMade")}</Badge>}
      {(w.history.waiting?.reviews?.length ?? 0) > 0 && (
        <KitLink href={`#${HISTORY_ID}`} style={{ fontSize: TYPE.caption, fontWeight: 600, color: K.accentDeep }}>
          {t("waitingBadge")}</KitLink>
      )}
    </div>
  );
}

function TourPage({ tourKey }: { tourKey: string }) {
  const t = useT(TW);
  const q = useQuery({
    queryKey: ["tour-workspace", tourKey],
    queryFn: () => apiGet<Workspace>(workspaceApi(tourKey)),
    retry: false,
  });
  const back = { href: "/admin/master-content", label: t("back") };
  if (q.isPending) {
    return (
      <PageFrame width="wide">
        <PageHeader title={t("documentTitle")} back={back} />
        <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", color: K.muted }}>
          <Spinner /> {t("loading")}
        </div>
      </PageFrame>
    );
  }
  // A failed re-read after a decision keeps the page (and what was just said) on screen.
  if (!q.data) {
    const notFound = q.error instanceof ApiError && q.error.status === 404;
    return (
      <PageFrame width="wide">
        <PageHeader title={t("documentTitle")} back={back} />
        <EmptyState title={notFound ? t("notFound") : t("loadFailed")}
          action={notFound ? undefined : <Button onClick={() => void q.refetch()}><RefreshCw size={14} /> {t("retry")}</Button>} />
      </PageFrame>
    );
  }
  const w = q.data;
  const s = w.summary;
  return (
    <PageFrame width="wide" testId="tour-workspace">
      <PageHeader
        title={s.name}
        documentTitle={`${s.name} · ${t("documentTitle")}`}
        back={back}
        description={t("description")}
        actions={<HeaderBadges w={w} t={t} />}
      />
      <div style={{ display: "grid", gap: SPACE.lg }}>
        <MissingSection w={w} t={t} />
        <SummarySection w={w} t={t} />
        <div style={GRID}>
          <DaysSection w={w} t={t} />
          <div style={{ display: "grid", gap: SPACE.lg, alignContent: "start" }}>
            <PlacesSection w={w} t={t} />
            <PhotosSection w={w} t={t} />
          </div>
        </div>
        <div style={GRID}>
          <PricesSection w={w} t={t} />
          <SupplierSection w={w} t={t} />
        </div>
        <div id={HISTORY_ID}><HistorySection w={w} t={t} tourKey={tourKey} /></div>
      </div>
    </PageFrame>
  );
}

export default function TourWorkspace({ tourKey }: { tourKey: string }) {
  return (
    <ToastProvider>
      <TourPage tourKey={tourKey} />
    </ToastProvider>
  );
}
