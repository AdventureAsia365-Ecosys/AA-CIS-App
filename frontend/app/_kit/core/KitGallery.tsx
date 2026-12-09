// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitGallery.tsx
// AA-994 S4a — the kit gallery: every core component in its states with static demo data, no backend. Shared by all
// apps that vendor the full core, so each app shows (and the visual job captures) the same thing. CIS renders it in
// admin Settings → UI kit; the gated `KitGallery` route of the visual job (root ADR 0016 decision 9, AA-994 S1d)
// renders it too. This first slice holds the components upstreamed from AA-Booking in S4a (Section, KpiTile,
// FilterBar, RowMenu, ConfirmModal, Money, DateText); S6a adds the form controls (Field, Input, Select, Textarea,
// Checkbox, Radio, DateField in a Field); the button variants (core Buttons.tsx: Button incl. dashed, LinkButton,
// IconButton, ButtonGroup, SegmentedControl, ChipButton, Switch, underline Tabs, ListButton, Pressable) have their
// own entry; S6b adds the Eyebrow (the section entry); AA-1033 the AI notice (its three variants); AA-1008 the
// ShellFrame (embedded in a box: a sidebar and topbar slot, the drawer below 768px); AA-1131 a DataTable whose rows
// open a Drawer (keyboard rows, the named and focus-trapped drawer, the named page-size select: the visual job's
// keyboard check drives it); the older core components join it with S1d. AA-1217: ConfirmModal v2 (the object and the
// consequence, `useConfirm()` awaiting the answer) and the toasts, with the undoable toast (its own ToastProvider, so
// the gallery works in an app shell without one). AA-1226 adds the ChangeDiff (an update with an enum, an id with a
// name, an instant, a boolean and a folded unchanged field). AA-1201 opens it with the scale: every productive type
// step, the spacing steps and the radius table (tokens.ts TYPE / TEXT, SPACE_STEPS / space(), RADIUS). AA-1234 adds the
// KpiTile v2 tiles (link, grouped number, delta, target, sparkline, not enough data) and the NeedsYouNow states: two
// sources with one failed (the total is a floor, Retry), the fixed-height skeleton, the trusted all clear with the
// next job, and the zero that is not an all clear. The visual job's needs-you-now spec measures them. AA-1232 adds the
// chart colours (the eight series slots in order, the chrome) and the kit Sparkline (plain, area, limits, a gap, empty).
// AA-1240 adds the RoleGate (a readable locked form, a hidden panel); AA-1242 the typed fields (a DateField whose
// calendar button stays at the box's edge in a narrow wrapper, the CountrySelect with an allowed list and a kept value).
//
// Demo dates are fixed values and the relative examples use a fixed "now" (no clock read during render), so the
// gallery renders the same text on the server and the client and in every screenshot.

import { Suspense, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Archive, CalendarCheck, ChevronRight, RefreshCw, Copy, Download, Eye, Lock, Menu, Pencil, Pin, Plus, Send, Trash2, X, XCircle,
} from "lucide-react";
import { Eyebrow, StatusBadge, Tabs } from "./primitives";
import { DataTable, type ColumnDef } from "./DataTable";
import { Drawer } from "./Drawer";
import {
  Button, ButtonGroup, ChipButton, IconButton, LinkButton, ListButton, Pressable, SegmentedControl, Switch,
} from "./Buttons";
import { ConfirmModal, useConfirm } from "./Modal";
import { ToastProvider, undoableToast, useToast } from "./Toast";
import { AiNotice } from "./AiNotice";
import { Section } from "./Section";
import { KpiTile } from "./KpiTile";
import { Sparkline } from "./Sparkline";
import { CHART, CHART_SERIES, CHART_TOOLTIP } from "./chart";
import { NeedsYouNow } from "./NeedsYouNow";
import type { NeedsRow, NeedsSource } from "./needsYouNow";
import { FilterBar } from "./FilterBar";
import { RowMenu } from "./RowMenu";
import { Money } from "./Money";
import { DateText, relativeTime } from "./DateText";
import { ChangeDiff } from "./ChangeDiff";
import { DateField } from "./DateField";
import { CountrySelect } from "./CountrySelect";
import { RoleGate } from "./RoleGate";
import { WriteOnly } from "./ReadOnly";
import { ShellFrame } from "./ShellFrame";
import { Checkbox, Field, Input, Radio, Select, Textarea } from "./FormControls";
import { K, TYPE, TEXT, RADIUS, SPACE_STEPS, sans, SPACE, space, type SpaceStep, type TypeStep } from "./tokens";
import { GALLERY_MESSAGES } from "./kitGallery.messages";
import { useLang, useT } from "./useI18n";

const GRID: React.CSSProperties = {
  display: "grid", gap: SPACE.md, gridTemplateColumns: "repeat(auto-fit, minmax(min(220px, 100%), 1fr))", minWidth: 0,
};

// AA-1226: a status move with a supplier id the server named, an instant, a flag and one unchanged field.
const DIFF_DEMO = {
  before: { status: "pre_departure", supplier_id: "00000000-0000-4000-8000-0000000000a1", auto_confirm: false, pax: 2 },
  after: {
    status: "on_trip", supplier_id: "00000000-0000-4000-8000-0000000000a2", auto_confirm: true, pax: 2,
    expires_at: "2026-10-09T07:05:00+00:00",
  },
  names: { "00000000-0000-4000-8000-0000000000a1": "Riverside Hotel Co", "00000000-0000-4000-8000-0000000000a2": "Lotus Boats" },
};

function Entry({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <div data-kit-gallery={id} style={{ display: "flex", flexDirection: "column", gap: 10, minWidth: 0 }}>
      <div style={{ fontSize: TYPE.caption, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.1em", color: K.muted }}>
        {title}
      </div>
      {children}
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div style={{ display: "flex", gap: SPACE.md, alignItems: "baseline", flexWrap: "wrap", fontSize: TYPE.small, color: K.body }}>
      <span style={{ width: 120, flexShrink: 0, color: K.muted }}>{label}</span>
      <span style={{ display: "inline-flex", gap: SPACE.lg, flexWrap: "wrap", minWidth: 0 }}>{children}</span>
    </div>
  );
}

type DemoTrip = { id: string; name: string; days: number; status: string };

// Invented demo rows (no real tour): five, so the three-row page shows the pager and its page-size select.
const DEMO_TRIPS: DemoTrip[] = [
  { id: "t1", name: "Lantern Valley Walk", days: 4, status: "approved" },
  { id: "t2", name: "Misty Ridge Cycle", days: 6, status: "pending" },
  { id: "t3", name: "Coral Bay Kayak", days: 3, status: "approved" },
  { id: "t4", name: "Pine Hollow Trek", days: 8, status: "held" },
  { id: "t5", name: "Salt Flat Sunrise", days: 2, status: "rejected" },
];

/** AA-1131 — a DataTable whose rows open a Drawer: keyboard rows (Tab, Enter), the drawer's name, initial focus, trap and
 *  focus return, and the named page-size select. The visual job's keyboard check drives this entry. */
function TableDemo() {
  const t = useT(GALLERY_MESSAGES);
  const [open, setOpen] = useState<DemoTrip | null>(null);
  const noteRef = useRef<HTMLInputElement>(null);
  const columns = useMemo<ColumnDef<DemoTrip, unknown>[]>(() => [
    { id: "name", header: t("colTrip"), accessorKey: "name" },
    // No column meta here: an app may type ColumnMeta with its own keys (Booking does), and the gallery is shared.
    { id: "days", header: t("colDays"), accessorKey: "days" },
    { id: "status", header: t("colStatus"), accessorKey: "status", cell: (c) => <StatusBadge status={c.row.original.status} /> },
  ], [t]);
  return (
    <div data-kit-gallery-state="drawer-open" style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
      <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("tableHint")}</div>
      <DataTable<DemoTrip> data={DEMO_TRIPS} columns={columns} tableId="kit-gallery-trips" getRowId={(r) => r.id}
        pageSize={3} pageSizeOptions={[3, 10]} searchable={false} onRowClick={setOpen} />
      <Drawer open={open !== null} onClose={() => setOpen(null)} title={open?.name} initialFocusRef={noteRef}
        testId="kit-gallery-drawer"
        footer={<Button size="sm" onClick={() => setOpen(null)}>{t("drawerSave")}</Button>}>
        {open && (
          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
              <StatusBadge status={open.status} />
              <span>{t("drawerDays", open.days)}</span>
            </div>
            <div>{t("drawerBody")}</div>
            <Field label={t("drawerNote")}>
              <Input ref={noteRef} defaultValue="" />
            </Field>
          </div>
        )}
      </Drawer>
    </div>
  );
}

/** The ShellFrame with demo slots, in a box (embedded): a sidebar, a topbar with the phone menu button, a page. */
function ShellDemo() {
  const t = useT(GALLERY_MESSAGES);
  const item: React.CSSProperties = { display: "block", padding: "7px 12px", borderRadius: 6, fontSize: TYPE.small, color: "inherit" };
  return (
    <div style={{ height: 240, border: `1px solid ${K.line}`, borderRadius: 10, overflow: "hidden" }}>
      <ShellFrame
        embedded
        sidebarId="kit-gallery-shell-sidebar"
        sidebar={(c) => (
          <nav aria-label={t("shellBrand")} style={{ width: 180, height: "100%", background: "var(--aa-side-bg)", color: "var(--aa-side-text)", padding: SPACE.md, boxSizing: "border-box" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: SPACE.sm }}>
              <span style={{ fontWeight: 600, color: K.accent }}>{t("shellBrand")}</span>
              {c.drawerOpen && (
                <IconButton label={t("shellCloseMenu")} variant="plain" onClick={c.closeDrawer}>
                  <X size={16} />
                </IconButton>
              )}
            </div>
            <span style={{ ...item, background: "var(--aa-side-panel)" }}>{t("shellNavHome")}</span>
            <span style={item}>{t("shellNavTrips")}</span>
          </nav>
        )}
        topbar={(c) => (
          <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm, padding: `${SPACE.sm} ${SPACE.md}`, borderBottom: `1px solid ${K.line}`, background: K.card, fontSize: TYPE.caption, color: K.muted }}>
            <IconButton label={t("shellMenu")} onClick={c.openDrawer} aria-controls={c.sidebarId} aria-expanded={c.drawerOpen}>
              <Menu size={16} />
            </IconButton>
            <span style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{t("shellTopbar")}</span>
          </div>
        )}
        mainStyle={{ padding: SPACE.lg, fontSize: TYPE.small, color: K.body }}
        mainId="kit-gallery-shell-main"
      >
        {t("shellBody")}
      </ShellFrame>
    </div>
  );
}

function Swatch({ color, label, border }: { color: string; label: string; border?: boolean }) {
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, fontSize: TYPE.caption, color: K.body }}>
      <span aria-hidden="true" style={{
        width: 14, height: 14, borderRadius: RADIUS.sm, background: color, flexShrink: 0,
        border: border ? `1px solid ${K.line}` : undefined,
      }} />
      {label}
    </span>
  );
}

/** AA-1232 — the chart tokens and the kit Sparkline (fixed demo numbers). */
function ChartDemo() {
  const t = useT(GALLERY_MESSAGES);
  const cell: React.CSSProperties = { display: "flex", flexDirection: "column", gap: SPACE.xs, minWidth: 0 };
  const cap: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted };
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md, minWidth: 0 }}>
      <div style={cell}>
        <span style={cap}>{t("chartSlots")}</span>
        <div style={{ display: "flex", gap: SPACE.md, flexWrap: "wrap" }}>
          {CHART_SERIES.map((c, i) => <Swatch key={c} color={c} label={t("chartSlot", i + 1)} />)}
        </div>
      </div>
      <div style={cell}>
        <span style={cap}>{t("chartChrome")}</span>
        <div style={{ display: "flex", gap: SPACE.md, flexWrap: "wrap" }}>
          <Swatch color={CHART.grid} label={t("chartGrid")} border />
          <Swatch color={CHART.axis} label={t("chartAxis")} />
          <Swatch color={CHART.label} label={t("chartLabel")} />
          <span style={{ ...CHART_TOOLTIP.contentStyle, padding: `${SPACE["2xs"]} ${SPACE.sm}` }}>{t("chartTooltip")}</span>
        </div>
      </div>
      <div style={cell}>
        <span style={cap}>{t("chartSparks")}</span>
        <div style={GRID}>
          <div style={cell}>
            <span style={cap}>{t("chartSparkPlain")}</span>
            <Sparkline values={[3.1, 2.9, 3.4, 3.2, 3.8, 3.6, 4.2]} width={120} testId="kit-gallery-spark-plain" />
          </div>
          <div style={cell}>
            <span style={cap}>{t("chartSparkArea")}</span>
            <Sparkline values={[4610, 4655, 4700, 4688, 4750, 4790, 4822, 4859]} width={120} area />
          </div>
          <div style={cell}>
            <span style={cap}>{t("chartSparkMarks")}</span>
            <Sparkline values={[38, 41, 52, 47, 63, 58, 71, 66]} width={120} height={44} min={0} max={95}
              marks={[{ value: 70, tone: "warning" }, { value: 85, tone: "danger" }]} />
          </div>
          <div style={cell}>
            <span style={cap}>{t("chartSparkGap")}</span>
            <Sparkline values={[12, 14, null, 15, 13, 17]} width={120} color={CHART_SERIES[1]} />
          </div>
          <div style={cell}>
            <span style={cap}>{t("chartSparkEmpty")}</span>
            <Sparkline values={[9]} width={120} />
          </div>
        </div>
      </div>
      <div style={cap}>{t("chartNote")}</div>
    </div>
  );
}

const TYPE_PX: Record<TypeStep, string> = {
  caption: "12/16", small: "13/18", body: "14/20", h3: "16/24", h2: "20/28", h1: "24/32", metric: "28/36",
};

/** AA-1201 — the scale itself: each type step with a sample line, the spacing steps as bars, the radius table. */
function ScaleDemo() {
  const t = useT(GALLERY_MESSAGES);
  const label: React.CSSProperties = { ...TEXT.caption, color: K.muted, width: 96, flexShrink: 0 };
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xl, minWidth: 0 }}>
      <div data-kit-scale="type" style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
        <div style={{ ...TEXT.small, fontWeight: 600, color: K.ink }}>{t("scaleType")}</div>
        {(Object.keys(TYPE) as TypeStep[]).map((s) => (
          <div key={s} style={{ display: "flex", gap: SPACE.md, alignItems: "baseline", minWidth: 0 }}>
            <span style={label}>{s} {TYPE_PX[s]}</span>
            <span style={{ ...TEXT[s], fontWeight: s === "caption" || s === "small" || s === "body" ? 400 : 600,
              color: K.ink, minWidth: 0, overflowWrap: "anywhere",
              fontVariantNumeric: s === "metric" ? "tabular-nums" : undefined }}>
              {s === "metric" ? "1,284" : t("scaleSample")}
            </span>
          </div>
        ))}
      </div>
      <div data-kit-scale="space" style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, minWidth: 0 }}>
        <div style={{ ...TEXT.small, fontWeight: 600, color: K.ink }}>{t("scaleSpace")}</div>
        {(Object.keys(SPACE_STEPS).map(Number) as SpaceStep[]).filter((s) => s > 0).sort((a, b) => a - b).map((s) => (
          <div key={s} style={{ display: "flex", gap: SPACE.md, alignItems: "center", minWidth: 0 }}>
            <span style={label}>space({s}) {SPACE_STEPS[s]}</span>
            <span aria-hidden style={{ width: space(s), height: SPACE.sm, background: K.accentSoft, border: `1px solid ${K.accentBorder}` }} />
          </div>
        ))}
      </div>
      <div data-kit-scale="radius" style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
        <div style={{ ...TEXT.small, fontWeight: 600, color: K.ink }}>{t("scaleRadius")}</div>
        <div style={{ display: "flex", gap: SPACE.lg, flexWrap: "wrap" }}>
          {Object.entries(RADIUS).map(([k, r]) => (
            <div key={k} style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, alignItems: "center" }}>
              <span aria-hidden style={{ width: 56, height: 40, borderRadius: r, background: K.card, border: `1px solid ${K.line}` }} />
              <span style={{ ...TEXT.caption, color: K.muted }}>{k} {r === RADIUS.pill ? "" : r}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

/** The form controls in their states; local state only, nothing is sent. */
function FormDemo() {
  const t = useT(GALLERY_MESSAGES);
  const [name, setName] = useState(() => t("formNameValue"));
  const [code, setCode] = useState("HAN-0");
  const [currency, setCurrency] = useState("USD");
  const [day, setDay] = useState("2026-11-14");
  const [note, setNote] = useState("");
  const [notify, setNotify] = useState(true);
  const [pay, setPay] = useState("card");
  return (
    <div style={GRID}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
        <Field label={t("formName")} required hint={t("formNameHint")}>
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label={t("formCode")} required error={code.length < 6 ? t("formCodeError") : undefined}>
          <Input value={code} onChange={(e) => setCode(e.target.value)} />
        </Field>
        <Field label={t("formCurrency")}>
          <Select value={currency} onChange={(e) => setCurrency(e.target.value)}
            options={[{ value: "USD", label: "USD" }, { value: "EUR", label: "EUR" }, { value: "VND", label: "VND" }]} />
        </Field>
        <Field label={t("formStart")}>
          <DateField value={day} onChange={setDay} style={{ height: 40, width: "100%" }} />
        </Field>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
        <Field label={t("formNote")} hint={t("formNoteHint")}>
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("formNotePlaceholder")} />
        </Field>
        <Field label={t("formLockedLabel")} locked hint={t("formLockedHint")}>
          <Input value="BK-2026-0142" disabled readOnly />
        </Field>
        <Field label={t("formPay")} as="div">
          <div style={{ display: "flex", gap: SPACE.lg, flexWrap: "wrap" }}>
            {(["card", "transfer"] as const).map((v) => (
              <Radio key={v} name="kit-gallery-pay" value={v} checked={pay === v} onChange={() => setPay(v)}
                label={t(v === "card" ? "formPayCard" : "formPayTransfer")} />
            ))}
          </div>
        </Field>
        <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
          <Checkbox checked={notify} onChange={(e) => setNotify(e.target.checked)} label={t("formNotify")} />
          <Checkbox checked={false} indeterminate onChange={() => {}} label={t("formSome")} />
          <Checkbox checked disabled onChange={() => {}} label={t("formDisabled")} />
        </div>
        <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
          <Input size="sm" placeholder={t("formSmall")} aria-label={t("formSmall")} style={{ width: 180 }} />
          <Select size="sm" aria-label={t("formStatus")} placeholder={t("formAnyStatus")} defaultValue=""
            options={[{ value: "open", label: t("filterOpen") }, { value: "closed", label: t("filterClosed") }]} />
        </div>
      </div>
    </div>
  );
}

/** Every kind of kit button; local state only, nothing is sent. */
function ButtonsDemo() {
  const t = useT(GALLERY_MESSAGES);
  const [pinned, setPinned] = useState(false);
  const [state, setState] = useState<"open" | "answered" | "all">("open");
  const [who, setWho] = useState<"existing" | "new">("existing");
  const [tab, setTab] = useState("overview");
  const [view, setView] = useState<"grid" | "table">("grid");
  const [place, setPlace] = useState("hoan-kiem");
  const [cats, setCats] = useState<string[]>(["hotel"]);
  const [mail, setMail] = useState(true);
  const noop = () => {};
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, minWidth: 0 }}>
      <Row label={t("btnBrand")}>
        <Button variant="primary" onClick={noop}>{t("btnSave")}</Button>
        <Button onClick={noop}>{t("btnExplore")}</Button>
        <Button variant="ghost" onClick={noop}>{t("btnCancel")}</Button>
        <Button variant="danger" onClick={noop}>{t("btnDelete")}</Button>
        <Button variant="dashed" onClick={noop}><Plus size={14} /> {t("btnAddDay")}</Button>
        <Button size="sm" onClick={noop}>{t("btnSmall")}</Button>
        <Button variant="primary" disabled>{t("btnDisabled")}</Button>
      </Row>
      <Row label={t("btnLink")}>
        <LinkButton onClick={noop}>{t("btnShowAll")}</LinkButton>
        <LinkButton tone="muted" aria-expanded onClick={noop}>{t("btnHide")}</LinkButton>
        <LinkButton tone="danger" size="sm" onClick={noop}>{t("btnRemove")}</LinkButton>
        <LinkButton weight="regular" truncate title={t("btnFile")} onClick={noop} style={{ maxWidth: 200 }}>
          <Download size={13} />
          {t("btnFile")}
        </LinkButton>
        <LinkButton disabled>{t("btnDisabled")}</LinkButton>
      </Row>
      <Row label={t("btnIcon")}>
        <IconButton label={t("btnEdit")} onClick={noop}><Pencil size={14} /></IconButton>
        <IconButton label={t("btnRemoveRow")} variant="plain" size="sm" tone="danger" onClick={noop}>
          <Trash2 size={14} />
        </IconButton>
        <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.xs, padding: "2px 4px 2px 10px",
          borderRadius: 999, background: K.accentSoft, fontSize: TYPE.caption, color: K.accentDeep }}>
          {t("btnChip")}
          <IconButton label={t("btnRemoveChip")} variant="plain" size="xs" round onClick={noop}><X size={12} /></IconButton>
        </span>
        <IconButton label={t("btnPin")} pressed={pinned} onClick={() => setPinned((p) => !p)}><Pin size={14} /></IconButton>
        <IconButton label={t("btnSend")} disabled><Send size={14} /></IconButton>
        <span style={{ display: "inline-grid", placeItems: "center", width: 96, height: 56, borderRadius: 8,
          background: "var(--aa-hero-bg)" }}>
          <IconButton label={t("btnNextPhoto")} variant="overlay" onClick={noop}><ChevronRight size={16} /></IconButton>
        </span>
      </Row>
      <Row label={t("btnGroup")}>
        <ButtonGroup label={t("btnRowActions")} gap="sm">
          <IconButton label={t("btnPreview")} onClick={noop}><Eye size={14} /></IconButton>
          <IconButton label={t("btnEdit")} onClick={noop}><Pencil size={14} /></IconButton>
          <IconButton label={t("btnSend")} onClick={noop}><Send size={14} /></IconButton>
        </ButtonGroup>
        <ButtonGroup label={t("btnViewSwitch")} attached>
          <Button size="sm" variant={view === "grid" ? "secondary" : "ghost"} aria-pressed={view === "grid"}
            onClick={() => setView("grid")}>{t("btnGrid")}</Button>
          <Button size="sm" variant={view === "table" ? "secondary" : "ghost"} aria-pressed={view === "table"}
            onClick={() => setView("table")}>{t("btnTable")}</Button>
        </ButtonGroup>
      </Row>
      <Row label={t("btnChoice")}>
        <SegmentedControl label={t("btnState")} appearance="chips" size="sm" value={state} onChange={setState}
          options={[
            { value: "open", label: t("btnWaiting") },
            { value: "answered", label: t("btnAnswered"), count: 3 },
            { value: "all", label: t("btnAll") },
          ]} />
        <SegmentedControl label={t("btnCustomer")} value={who} onChange={setWho}
          options={[{ value: "existing", label: t("btnExisting") }, { value: "new", label: t("btnNewLead") }]} />
      </Row>
      <Row label={t("btnChips")}>
        {(["hotel", "guide", "transport"] as const).map((c) => (
          <ChipButton key={c} role="checkbox" selected={cats.includes(c)}
            onClick={() => setCats((cur) => (cur.includes(c) ? cur.filter((x) => x !== c) : [...cur, c]))}>
            {t(c === "hotel" ? "btnCatHotel" : c === "guide" ? "btnCatGuide" : "btnCatTransport")}
          </ChipButton>
        ))}
      </Row>
      <Row label={t("btnSwitch")}>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 10 }}>
          <Switch label={t("btnPayMail")} checked={mail} onChange={setMail} />
          <span>{t("btnPayMail")}</span>
        </span>
        <Switch label={t("btnDisabled")} checked={false} onChange={() => {}} disabled />
      </Row>
      <Row label={t("btnTabs")}>
        <Tabs variant="underline" ariaLabel={t("btnSections")} active={tab} onChange={setTab}
          tabs={[
            { key: "overview", label: t("btnOverview") },
            { key: "proposals", label: t("btnProposals"), count: 2 },
            { key: "documents", label: t("btnDocuments"), disabled: true, title: t("btnLater") },
          ]} />
      </Row>
      <Row label={t("btnList")}>
        <span style={{ display: "inline-flex", flexDirection: "column", gap: SPACE.sm }}>
          <span role="listbox" aria-label={t("btnPlaces")} style={{ display: "flex", flexDirection: "column", width: 220,
            padding: SPACE.xs, borderRadius: 8, border: `1px solid ${K.line}`, background: K.card }}>
            {[["hoan-kiem", t("btnTile")], ["old-quarter", t("formNameValue")]].map(([v, l]) => (
              <ListButton key={v} role="option" selected={place === v} onClick={() => setPlace(v)}>{l}</ListButton>
            ))}
          </span>
          <span role="menu" aria-label={t("menuTitle")} style={{ display: "flex", flexDirection: "column", width: 220,
            padding: SPACE.xs, borderRadius: 8, border: `1px solid ${K.line}`, background: K.card }}>
            <ListButton role="menuitem" onClick={noop}><Copy size={14} /> {t("menuDuplicate")}</ListButton>
            <ListButton role="menuitem" tone="danger" onClick={noop}><XCircle size={14} /> {t("btnCancelCase")}</ListButton>
          </span>
        </span>
      </Row>
      <Row label={t("btnPressable")}>
        <span style={{ display: "inline-block", width: 160 }}>
          <Pressable ariaLabel={t("btnOpenPhoto")} onClick={noop}
            style={{ height: 96, borderRadius: 8, background: "var(--aa-hero-bg)", color: "var(--aa-on-solid)",
              fontSize: TYPE.caption, display: "grid", placeItems: "end start", padding: SPACE.sm }}>
            {t("btnTile")}
          </Pressable>
        </span>
      </Row>
    </div>
  );
}

/** The fixed "now" of the relative examples: 9 Oct 2026, 07:05 UTC. */
const DEMO_NOW = Date.UTC(2026, 9, 9, 7, 5);

type ConfirmDemo = null | "plain" | "danger" | "busy";

/** AA-1217 — `useConfirm()`: the page awaits the dialog's answer (null on Cancel, else the reason). */
function AwaitConfirmDemo() {
  const t = useT(GALLERY_MESSAGES);
  const { confirm, confirmDialog } = useConfirm();
  const [answer, setAnswer] = useState<string | null>(null);
  async function ask() {
    const a = await confirm({
      title: t("awaitTitle"), objectLabel: t("awaitObjectLabel"), object: t("awaitObject"),
      consequence: t("awaitConsequence"), confirmLabel: t("awaitAction"), destructive: true,
      reason: { label: t("reasonLabel"), required: true }, testId: "kit-gallery-await-confirm",
    });
    setAnswer(a ? t("answerConfirmed", a.reason) : t("answerCancelled"));
  }
  return (
    <>
      {confirmDialog}
      <Button size="sm" variant="secondary" data-kit-gallery-state="confirm-await" onClick={() => void ask()}>
        {t("openAwait")}
      </Button>
      {answer && (
        <span data-testid="kit-gallery-await-answer" style={{ fontSize: TYPE.caption, color: K.muted }}>{t("lastAnswer", answer)}</span>
      )}
    </>
  );
}

/** AA-1217 — the toasts: success, error with an action, and the undoable toast (no backend: the "commit" is a line). */
function ToastButtons() {
  const t = useT(GALLERY_MESSAGES);
  const toast = useToast();
  const [log, setLog] = useState<string | null>(null);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
      <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
        <Button size="sm" variant="secondary" data-kit-gallery-state="toast-success"
          onClick={() => toast.success(t("toastSaved"))}>
          {t("toastSuccess")}
        </Button>
        <Button size="sm" variant="secondary" data-kit-gallery-state="toast-error"
          onClick={() => toast.error(t("toastErrorMsg"), { action: { label: t("toastRetry"), onClick: () => {} } })}>
          {t("toastError")}
        </Button>
        <Button size="sm" variant="secondary" data-kit-gallery-state="toast-undo" onClick={() => {
          setLog(null);
          undoableToast(toast, t("toastUndoMsg"), {
            onUndo: () => setLog(t("toastUndone")),
            onCommit: () => setLog(t("toastCommitted")),
          });
        }}>
          {t("toastUndo")}
        </Button>
      </div>
      <div data-testid="kit-gallery-toast-log" style={{ fontSize: TYPE.caption, color: K.muted }}>{log ?? t("toastNote")}</div>
    </div>
  );
}

/** AA-1234 — the NeedsYouNow states on fixed data (the "now" of the relative examples, so every capture reads the
 *  same): bands with one failed source (Retry brings it back), the skeleton, the trusted all clear, the zero that a
 *  missing source keeps from being an all clear. */
function NeedsDemo() {
  const t = useT(GALLERY_MESSAGES);
  const [booking, setBooking] = useState<NeedsSource["state"]>("error");
  const go = "#kit-gallery-needs";
  const rows: NeedsRow[] = [
    { kind: "item", id: "bill-oct", source: "booking", band: "late", type: t("needsTypeBill"), title: t("needsBill"),
      reason: t("needsBillReason"), since: "2026-10-01T03:00:00Z", dueAt: "2026-10-07", action: { label: t("needsPay"), href: go } },
    { kind: "item", id: "hold-lantern", source: "booking", band: "late", type: t("needsTypeHold"), title: DEMO_TRIPS[0].name,
      reason: t("needsHoldReason"), since: "2026-10-08T09:00:00Z", dueAt: "2026-10-09T05:00:00Z",
      action: { label: t("needsChase"), href: go } },
    { kind: "item", id: "price-misty", source: "booking", band: "due_today", type: t("needsTypePrice"), title: DEMO_TRIPS[1].name,
      reason: t("needsPriceReason"), since: "2026-10-08T02:00:00Z", dueAt: "2026-10-09T10:00:00Z",
      action: { label: t("needsReview"), href: go } },
    { kind: "queue", id: "agency-invoices", source: "booking", band: "due_today", label: t("needsInvoices"), count: 3,
      oldestAt: "2026-10-06T01:00:00Z", dueAt: "2026-10-09T17:00:00Z", href: go },
    { kind: "queue", id: "covers", source: "cis", band: "do", label: t("needsCovers"), count: 312,
      oldestAt: "2026-09-30T00:00:00Z", href: go, actionLabel: t("needsOpenOldest") },
    ...[2, 3, 4].map((i): NeedsRow => ({
      kind: "item", id: `tour-${DEMO_TRIPS[i].id}`, source: "cis", band: "decide", type: t("needsTypeTour"),
      title: DEMO_TRIPS[i].name, reason: t("needsTourReason"), since: `2026-10-0${i + 3}T08:00:00Z`,
      action: { label: t("needsReview"), href: go },
    })),
    { kind: "queue", id: "places-held", source: "cis", band: "watch", label: t("needsPlaces"), count: 14,
      oldestAt: "2026-09-12T00:00:00Z", countsTowardTotal: false, href: go },
    { kind: "queue", id: "settings", source: "cis", band: "waiting", label: t("needsSettings"), count: 0, href: go },
    { kind: "queue", id: "erasure", source: "cis", band: "waiting", label: t("needsErasure"), count: 0, href: go },
  ];
  const cis: NeedsSource = { id: "cis", label: "CIS", state: "ok", checkedAt: "2026-10-09T07:04:00Z" };
  const sources: NeedsSource[] = [cis, {
    id: "booking", label: "Booking", state: booking, checkedAt: "2026-10-09T06:40:00Z",
    onRetry: () => setBooking("ok"),
  }];
  const note = (text: string) => <div style={{ fontSize: TYPE.caption, color: K.muted }}>{text}</div>;
  return (
    <div id="kit-gallery-needs" style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
      {note(t("needsNote"))}
      <div data-kit-gallery-state="needs-retried" style={{ display: "contents" }}>
        <NeedsYouNow testId="kit-gallery-needs-full" rows={rows} sources={sources} now={DEMO_NOW} perBand={3}
          actions={(
            <Button size="sm" variant="ghost" onClick={() => setBooking("error")}>
              <RefreshCw size={13} /> {t("needsRefresh")}
            </Button>
          )} />
      </div>
      <div style={{ ...GRID, gridTemplateColumns: "repeat(auto-fit, minmax(min(340px, 100%), 1fr))" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
          {note(t("needsLoadingNote"))}
          <NeedsYouNow testId="kit-gallery-needs-loading" rows={undefined} now={DEMO_NOW}
            sources={[{ ...cis, state: "loading", checkedAt: null }]} />
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
          {note(t("needsClearNote"))}
          <NeedsYouNow testId="kit-gallery-needs-clear" rows={rows.filter((r) => r.kind === "queue" && r.count === 0)}
            now={DEMO_NOW} sources={[cis, { id: "booking", label: "Booking", state: "ok", checkedAt: "2026-10-09T07:03:00Z" }]}
            nextJob={{ label: t("needsNext"), href: go }} />
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
          {note(t("needsUnconfirmedNote"))}
          <NeedsYouNow testId="kit-gallery-needs-unconfirmed" rows={[]} now={DEMO_NOW}
            sources={[cis, { id: "booking", label: "Booking", state: "error", onRetry: () => {} }]}
            nextJob={{ label: t("needsNext"), href: go }} />
        </div>
      </div>
    </div>
  );
}

/** AA-1240: the same small form behind a "change" gate (values visible, fields disabled, Save hidden) and a "see"
 *  gate (the panel only). Local state only, nothing is sent. */
function RoleGateDemo() {
  const t = useT(GALLERY_MESSAGES);
  const form = (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
      <Field label={t("roleGatePrefix")}>
        <Input defaultValue="NWD" />
      </Field>
      <Field label={t("roleGateTerms")}>
        <Textarea defaultValue={t("roleGateTermsValue")} rows={2} />
      </Field>
      <WriteOnly>
        <span><Button variant="primary">{t("roleGateSave")}</Button></span>
      </WriteOnly>
    </div>
  );
  return (
    <div style={GRID}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
        <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("roleGateChangeNote")}</span>
        <RoleGate allowed={false} role={t("roleGateRole")} holder={t("roleGateHolder")} action={{ onClick: () => {} }}>
          {form}
        </RoleGate>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, minWidth: 0 }}>
        <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("roleGateSeeNote")}</span>
        <div style={{ border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, background: K.card }}>
          <RoleGate allowed={false} need="see" role={t("roleGateRole")} holder={t("roleGateHolder")}
            action={{ label: t("roleGateSeeAction"), onClick: () => {} }}>
            {form}
          </RoleGate>
        </div>
      </div>
    </div>
  );
}

/** AA-1242: a DateField in a narrow wrapper (the calendar button stays at the box's edge) and the CountrySelect. */
function TypedFieldsDemo() {
  const t = useT(GALLERY_MESSAGES);
  const [day, setDay] = useState("2026-11-03");
  const [dest, setDest] = useState("LA");
  const [nat, setNat] = useState("");
  return (
    <div style={GRID}>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
        <Field label={t("typedDate")} hint={t("typedDateHint")}>
          <DateField value={day} onChange={setDay} wrapperStyle={{ width: 200, maxWidth: "100%" }} />
        </Field>
        <Field label={t("typedNationality")}>
          <CountrySelect value={nat} onChange={(e) => setNat(e.target.value)} />
        </Field>
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.lg, minWidth: 0 }}>
        <Field label={t("typedDestination")} hint={t("typedDestinationHint")}>
          <CountrySelect value={dest} onChange={(e) => setDest(e.target.value)} allowed={["KH", "LA", "TH", "VN"]} />
        </Field>
        <Field label={t("typedStored")} hint={t("typedStoredHint")}>
          <CountrySelect value="JP" onChange={() => {}} allowed={["KH", "LA", "TH", "VN"]} />
        </Field>
      </div>
    </div>
  );
}

export function KitGallery() {
  const t = useT(GALLERY_MESSAGES);
  const [confirm, setConfirm] = useState<ConfirmDemo>(null);
  const close = () => setConfirm(null);
  const lang = useLang();

  return (
    <div data-testid="kit-gallery" style={{ display: "flex", flexDirection: "column", gap: 28, minWidth: 0, fontFamily: sans }}>
      <Entry id="scale" title={t("scaleTitle")}>
        <ScaleDemo />
      </Entry>
      <Entry id="section" title={t("sectionTitle")}>
        <div style={GRID}>
          <Section title={t("sectionTitle")} description={t("sectionDesc")}
            actions={<Button size="sm" variant="ghost">{t("edit")}</Button>}>
            <div style={{ fontSize: TYPE.small, color: K.body }}>{t("sectionBody")}</div>
          </Section>
          <Section title={t("sectionFlush")} padded={false}>
            <div style={{ padding: `${SPACE.md} ${space(5)}`, fontSize: TYPE.small, color: K.body, borderBottom: `1px solid ${K.line2}` }}>
              {t("sectionFlushBody")}
            </div>
            <div style={{ padding: `${SPACE.md} ${space(5)}`, fontSize: TYPE.small, color: K.body }}>{t("sectionFlushBody")}</div>
          </Section>
          <Section>
            <Eyebrow>{t("eyebrow")}</Eyebrow>
            <div style={{ fontSize: TYPE.small, color: K.body }}>{t("eyebrowBody")}</div>
          </Section>
        </div>
      </Entry>

      <Entry id="kpi" title={t("kpiTitle")}>
        <div data-kit-gallery-state="infotip-open" style={GRID}>
          <KpiTile label={t("kpiBookings")} value="128" hint={t("kpiUp")} hintTone="success" tone="success"
            icon={<CalendarCheck size={16} />} info={t("kpiInfo")} />
          <KpiTile label={t("kpiRevenue")} value={<Money amount="48210.5" currency="USD" />} hint={t("kpiDown")}
            hintTone="danger" />
          <KpiTile label={t("kpiLoading")} value={undefined} />
          <KpiTile label={t("kpiEmpty")} value={null} />
        </div>
        <div style={GRID}>
          <KpiTile size="sm" label={t("kpiMargin")} value="-1,204.00 USD" valueTone="danger" />
          <KpiTile size="sm" label={t("kpiMargin")} value="3,980.00 USD" valueTone="success" hint={t("kpiUp")} />
          <KpiTile size="sm" label={t("kpiBookings")} value="42" />
        </div>
      </Entry>

      <Entry id="kpi-v2" title={t("kpiV2Title")}>
        <div style={GRID}>
          <KpiTile testId="kit-gallery-kpi-link" label={t("kpiV2Tours")} value={4859} href="#kit-gallery-kpi-v2"
            info={t("kpiV2Info")} delta={{ value: 37, label: t("kpiV2LastWeek") }}
            target={{ value: 5000, editHref: "#kit-gallery-kpi-v2" }}
            trend={[4610, 4655, 4700, 4688, 4750, 4790, 4822, 4859]} />
          <KpiTile label={t("kpiV2Lead")} value={2.4} unit="d" decimals={1} tone="info"
            delta={{ value: -12.5, percent: true, good: "down", label: t("kpiV2LastWeek") }}
            trend={[3.1, 2.9, 3.0, 2.7, 2.6, 2.4]} />
          <KpiTile label={t("kpiV2Margin")} value={null} notEnoughData={t("kpiV2NoCost")} trend={[]}
            target={{ value: 18 }} unit="%" />
          <KpiTile label={t("kpiLoading")} value={undefined} reserveHint trend={null} />
        </div>
      </Entry>

      <Entry id="needs-you-now" title={t("needsTitle")}>
        <NeedsDemo />
      </Entry>

      <Entry id="filterbar" title={t("filterTitle")}>
        <Suspense fallback={null}>
          <FilterBar
            testId="kit-gallery-filterbar"
            search={{ key: "kg_q", placeholder: t("filterSearch") }}
            selects={[{
              key: "kg_status", label: t("filterStatus"), allLabel: t("filterAllStatuses"), width: 160,
              options: [{ value: "open", label: t("filterOpen") }, { value: "closed", label: t("filterClosed") }],
            }]}
            dateRange={{ fromKey: "kg_from", toKey: "kg_to", label: t("filterCreated") }}
          />
        </Suspense>
        <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("filterNote")}</div>
      </Entry>

      <Entry id="form" title={t("formTitle")}>
        <FormDemo />
      </Entry>

      <Entry id="buttons" title={t("btnTitle")}>
        <ButtonsDemo />
      </Entry>

      <Entry id="rowmenu" title={t("menuTitle")}>
        <div data-kit-gallery-state="rowmenu-open">
          <RowMenu
            testId="kit-gallery-rowmenu"
            items={[
              { label: t("menuView"), icon: <Eye size={14} />, onSelect: () => {} },
              { label: t("menuDuplicate"), icon: <Copy size={14} />, onSelect: () => {} },
              { label: t("menuLocked"), icon: <Lock size={14} />, onSelect: () => {}, disabled: true },
              { label: t("menuArchive"), icon: <Archive size={14} />, onSelect: () => {}, danger: true, divider: true },
            ]}
          />
        </div>
      </Entry>

      <Entry id="confirm" title={t("confirmTitle")}>
        <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
          <Button size="sm" data-kit-gallery-state="confirm-plain" onClick={() => setConfirm("plain")}>{t("openConfirm")}</Button>
          <Button size="sm" variant="danger" data-kit-gallery-state="confirm-reason" onClick={() => setConfirm("danger")}>
            {t("openDanger")}
          </Button>
          <Button size="sm" variant="ghost" data-kit-gallery-state="confirm-busy-error" onClick={() => setConfirm("busy")}>
            {t("openBusy")}
          </Button>
          <AwaitConfirmDemo />
        </div>
        <ConfirmModal open={confirm === "plain"} onClose={close} onConfirm={close}
          title={t("confirmPlainTitle")} objectLabel={t("tourLabel")} object={DEMO_TRIPS[0].name}
          consequence={t("confirmPlainBody")} />
        <ConfirmModal open={confirm === "danger"} onClose={close} onConfirm={close} destructive
          title={t("confirmDangerTitle")} objectLabel={t("tourLabel")} object={DEMO_TRIPS[1].name}
          body={t("confirmDangerBody")} consequence={t("confirmDangerConsequence")} confirmLabel={t("confirmDangerAction")}
          reason={{ label: t("reasonLabel"), required: true, placeholder: t("reasonPlaceholder") }} />
        <ConfirmModal open={confirm === "busy"} onClose={close} onConfirm={close} destructive busy
          title={t("confirmDangerTitle")} body={t("confirmDangerBody")} confirmLabel={t("confirmDangerAction")}
          error={t("confirmError")} />
      </Entry>

      <Entry id="toast" title={t("toastTitle")}>
        <ToastProvider>
          <ToastButtons />
        </ToastProvider>
      </Entry>

      <Entry id="ai-notice" title={t("aiNoticeTitle")}>
        <div style={{ display: "flex", flexDirection: "column", gap: 10, maxWidth: 640 }}>
          <AiNotice testId="kit-gallery-ai-staff" />
          <AiNotice variant="publisher" testId="kit-gallery-ai-publisher" />
          <AiNotice variant="traveller" testId="kit-gallery-ai-traveller" />
          <AiNotice variant="narration" testId="kit-gallery-ai-narration" />
          <div style={{ display: "flex", alignItems: "center", gap: SPACE.sm }}>
            <AiNotice variant="publisher" form="badge" testId="kit-gallery-ai-badge" />
            <AiNotice variant="staff" form="badge" testId="kit-gallery-ai-badge-staff" />
          </div>
        </div>
      </Entry>

      <Entry id="table" title={t("tableTitle")}>
        <TableDemo />
      </Entry>

      <Entry id="shell" title={t("shellTitle")}>
        <ShellDemo />
      </Entry>

      <Entry id="formats" title={t("formatTitle")}>
        <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
          <Row label={t("fmtMoney")}>
            <Money amount="1845" currency="USD" />
            <Money amount="2390.5" currency="eur" />
            <Money amount="12500000" currency="VND" />
            <Money amount="1.2345" currency="KWD" strong />
          </Row>
          <Row label={t("fmtDay")}>
            <DateText value="2026-10-09" />
          </Row>
          <Row label={t("fmtInstant")}>
            <DateText value="2026-10-09T07:05:00Z" />
            <DateText value="2026-10-09T07:05:00Z" withTime />
          </Row>
          <Row label={t("fmtRelative")}>
            {["2026-10-09T07:04:40Z", "2026-10-09T06:40:00Z", "2026-10-09T04:05:00Z", "2026-10-07T07:05:00Z",
              "2026-09-20T07:05:00Z"].map((v) => <span key={v}>{relativeTime(v, DEMO_NOW, lang)}</span>)}
          </Row>
          <Row label={t("fmtEmpty")}>
            <Money amount={null} currency="USD" />
            <DateText value={null} />
          </Row>
        </div>
      </Entry>

      <Entry id="change-diff" title={t("diffTitle")}>
        <ChangeDiff
          before={DIFF_DEMO.before}
          after={DIFF_DEMO.after}
          names={DIFF_DEMO.names}
          valueLabel={(field, value) => (field === "status" && value === "pre_departure" ? "Before departure" : null)}
        />
      </Entry>

      <Entry id="role-gate" title={t("roleGateTitle")}>
        <RoleGateDemo />
      </Entry>

      <Entry id="typed-fields" title={t("typedTitle")}>
        <TypedFieldsDemo />
      </Entry>

      {/* AA-1232: last, so a taller entry above never moves (the pixel capture of an entry taller than the viewport
          scrolls the page). */}
      <Entry id="charts" title={t("chartTitle")}>
        <ChartDemo />
      </Entry>
    </div>
  );
}
