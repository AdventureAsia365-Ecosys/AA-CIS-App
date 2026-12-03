// app/admin/overview/_components/opsUi.tsx
// AA-858 — small building blocks shared by the four ops-overview cards (kit tokens only, inline styles).
import { CloudOff, ExternalLink } from "lucide-react";
import { Badge, K, sans, useIsPhone, useT, SPACE, TYPE, space } from "../../../_kit";
import type { Lang } from "../../../_kit/core/i18n";
import { SourceHint } from "./SourceHint";
import { APP_STATUS_LABEL, type AppStatus } from "../../../../lib/platform";
import { APP_STATUS_MESSAGES } from "../../../../lib/platform.messages";
import { OPS } from "./ops.messages";
import type { HealthState, Unavailable } from "./opsTypes";

export const fmtInt = (n: number | null | undefined) => (n == null ? "—" : Number(n).toLocaleString("en-US"));

export const fmtUsd = (n: number | null | undefined) =>
  n == null
    ? "—"
    : `$${Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export function fmtMs(ms: number | null | undefined): string {
  if (ms == null) return "—";
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`;
}

/** "2026-10-19" → "Oct 19" ("19 thg 10" in Vietnamese; UTC date, no time zone shift). */
export function fmtDay(iso: string, lang: Lang = "en"): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  return d.toLocaleDateString(lang === "vi" ? "vi-VN" : "en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

/** Traffic state -> app status, the backend's app_health.TRAFFIC_TO_STATUS (only used when `overall` is missing). */
const TRAFFIC_TO_STATUS: Record<HealthState, AppStatus> = { ok: "ok", warn: "degraded", alarm: "degraded", unknown: "unknown" };

/** S243 — an app's status pill, with the same words as /admin/platform/apps (lib/platform APP_STATUS_LABEL). */
export function AppStatusPill({ status, state }: { status?: AppStatus; state: HealthState }) {
  const t = useT(APP_STATUS_MESSAGES);
  const code = status && Object.hasOwn(APP_STATUS_LABEL, status) ? status : TRAFFIC_TO_STATUS[state] ?? "unknown";
  const s = APP_STATUS_LABEL[code] ?? APP_STATUS_LABEL.unknown;
  return (
    <Badge tone={s.tone} dot>
      {Object.hasOwn(APP_STATUS_LABEL, code) ? t(code) : s.label}
    </Badge>
  );
}

/** One ops-overview card: title, optional source hint, optional link-out, body. */
export function OpsCard({
  title,
  subtitle,
  source,
  link,
  testId,
  children,
}: {
  title: string;
  subtitle?: string;
  source?: string;
  link?: { href: string; label: string; external?: boolean; hint?: string };
  testId: string;
  children: React.ReactNode;
}) {
  const phone = useIsPhone();
  return (
    <section
      data-testid={testId}
      style={{
        background: K.card,
        border: `1px solid ${K.line}`,
        borderRadius: 12,
        padding: phone ? `${SPACE.md} ${SPACE.md}` : `${SPACE.lg} ${space(5)}`,
        minWidth: 0,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: SPACE.md,
          flexWrap: "wrap",
          marginBottom: SPACE.md,
        }}
      >
        <div style={{ minWidth: 0 }}>
          <h2
            style={{
              margin: 0,
              fontSize: TYPE.body,
              fontWeight: 600,
              color: K.ink,
              fontFamily: sans,
            }}
          >
            {title}
            {source && <SourceHint source={source} />}
          </h2>
          {subtitle && <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE["2xs"] }}>{subtitle}</div>}
        </div>
        {link && (
          <a
            href={link.href}
            title={link.hint}
            target={link.external ? "_blank" : undefined}
            rel={link.external ? "noopener noreferrer" : undefined}
            style={{
              fontSize: TYPE.caption,
              color: K.accentDeep,
              textDecoration: "none",
              fontWeight: 500,
              display: "inline-flex",
              alignItems: "center",
              gap: SPACE.xs,
              whiteSpace: "nowrap",
            }}
          >
            {link.label}
            {link.external ? <ExternalLink size={12} aria-hidden /> : " →"}
          </a>
        )}
      </div>
      {children}
    </section>
  );
}

/** A section the backend could not fill: a calm note with its plain-English reason, never raw JSON. */
export function UnavailableNote({ section }: { section: Unavailable }) {
  const t = useT(OPS);
  return (
    <div
      data-testid="ops-unavailable"
      style={{
        display: "flex",
        alignItems: "center",
        gap: SPACE.sm,
        padding: `${SPACE.md} ${SPACE.lg}`,
        background: K.bg,
        border: `1px dashed ${K.line}`,
        borderRadius: 10,
        color: K.muted,
        fontSize: TYPE.small,
      }}
    >
      <CloudOff size={18} style={{ color: K.muted2, flexShrink: 0 }} aria-hidden />
      <span>{section.message || t("unavailable")}</span>
    </div>
  );
}

/** A KPI tile: label (+ source hint), big value, optional small line under it. `data-kpi` marks it for the e2e
 * check that every number tile names its source. */
export function Kpi({
  label,
  value,
  source,
  sub,
  subTone,
  color = K.ink,
  testId,
  compact,
}: {
  label: string;
  value: React.ReactNode;
  source: string;
  sub?: React.ReactNode;
  subTone?: "good" | "bad" | "muted";
  color?: string;
  testId?: string;
  /** Smaller value font for tiles with three KPIs side by side (phone width). */
  compact?: boolean;
}) {
  const subColor = subTone === "good" ? K.success : subTone === "bad" ? K.danger : K.muted;
  return (
    <div
      data-testid={testId}
      data-kpi=""
      style={{
        background: K.bg,
        border: `1px solid ${K.line}`,
        borderRadius: 10,
        padding: compact ? `${SPACE.sm} ${SPACE.sm}` : `${SPACE.sm} ${SPACE.md}`,
        minWidth: 0,
      }}
    >
      <div
        style={{
          fontSize: TYPE.caption,
          fontWeight: 600,
          color: K.muted,
          minWidth: 0,
        }}
      >
        {label}
        <SourceHint source={source} />
      </div>
      <div
        style={{
          fontSize: compact ? TYPE.h3 : TYPE.h2,
          fontWeight: 600,
          color,
          fontVariantNumeric: "tabular-nums",
          letterSpacing: "-0.02em",
          marginTop: SPACE["2xs"],
          whiteSpace: "nowrap",
        }}
      >
        {value}
      </div>
      {sub != null && <div style={{ fontSize: TYPE.caption, color: subColor, marginTop: SPACE["2xs"] }}>{sub}</div>}
    </div>
  );
}

/** "+12% vs previous 7 days" / "−5% …" / "new" — growth is good for traffic metrics. */
export function ChangeLine({ pct, prev }: { pct: number | null | undefined; prev: number | null | undefined }) {
  const t = useT(OPS);
  if (prev == null) return null;
  if (pct == null) return <span>{prev === 0 ? t("noneBefore") : "—"}</span>;
  const sign = pct > 0 ? "+" : pct < 0 ? "−" : "±";
  return <span>{t("vsBefore", sign, Math.abs(pct))}</span>;
}

/** A kit DataTable column whose head carries a source hint (AA-1006, was the TH / TD table styles). The column `id` is
 *  the visible label: on a phone the kit table draws a card per row and labels each value with the column id, where
 *  a head with a hint cannot be shown. Sorting is off (these tables keep the order the API sends). */
export function hintColumn(label: string, source: string, align: "left" | "right" = "right") {
  return {
    id: label,
    header: () => (
      <span style={{ whiteSpace: "normal" }}>
        {label}
        <SourceHint source={source} size={11} />
      </span>
    ),
    enableSorting: false,
    meta: { align },
  } as const;
}
