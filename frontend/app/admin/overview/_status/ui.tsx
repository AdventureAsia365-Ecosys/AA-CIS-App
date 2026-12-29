"use client";
// app/admin/overview/_status/ui.tsx — AA-1140: small shared pieces of the Ecosystem status page (kit only): the card
// frame with its own "as of" time, the grey "not measured yet" chip, level badges, chip filters and a sort picker.

import { createContext, useContext, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Badge, ChipButton, K, LinkButton, Section, Select, useFormat, useT, type Tone, SPACE, TYPE } from "../../../_kit";
import { flipChip, isStale, levelTone, sectionDown, type Section as Sec } from "@/lib/opsStatus";
import { STATUS } from "../status.messages";

export function useST() {
  return useT(STATUS);
}
export type ST = ReturnType<typeof useST>;
export type SKey = Parameters<ST>[0];

export const small = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.45 } as const;
export const rowWrap = { display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center" } as const;
export const num = { fontVariantNumeric: "tabular-nums" } as const;
/** S309 UAT F3: the box of an uptime strip (Services, External): up to `width` px, shrinking with its table cell or
 *  phone card (never wider than it, clipped), no gap past 24 cells. A card puts the strip next to its long column
 *  label; with a fixed minimum per cell the strip made the card, and the page, wider than a 390 px screen. */
export function stripBox(cells: number, width = 220): React.CSSProperties {
  return { display: "inline-flex", gap: cells > 24 ? 0 : SPACE["2xs"], alignItems: "stretch", height: 14, width,
    maxWidth: "100%", minWidth: 0, overflow: "hidden", verticalAlign: "middle" };
}

/** AA-1141: the page's freshness rule (cis.ops.status_stale_factor) and the clock of the last answer, so every card
 *  can grey its own "as of" chip once it is older than factor x its refresh time. */
export const Freshness = createContext<{ factor: number | null; nowMs: number }>({ factor: null, nowMs: 0 });

/** Is a card's data older than cis.ops.status_stale_factor x its refresh time? */
function useStale(asOf: string | null | undefined, refreshS: number | null | undefined): boolean {
  const fresh = useContext(Freshness);
  return isStale(asOf, refreshS, fresh.factor, fresh.nowMs);
}

/** A card's "as of" chip (AA-1141: grey "stale" when old, said in words, not by colour). */
function AsOf({ at, old, testId }: { at: string; old: boolean; testId: string }) {
  const t = useST();
  const { formatDateTime } = useFormat();
  const { factor } = useContext(Freshness);
  return (
    <span data-testid={`${testId}-asof`} title={old && factor ? t("staleNote", factor) : undefined}
      style={{ ...small, padding: `${SPACE["2xs"]} ${SPACE.sm}`, borderRadius: 999, border: `1px solid ${K.line}`,
        background: old ? K.line : "transparent" }}>
      {t("asOf", formatDateTime(at))}{old ? ` · ${t("stale")}` : ""}
    </span>
  );
}

/** One card of the page: kit Section with the section's own "as of" chip at the right of the header. */
export function Card({ title, testId, asOf, actions, children, stale, refreshS }: {
  title: ReactNode; testId: string; asOf?: string | null; actions?: ReactNode; children: ReactNode; stale?: boolean;
  refreshS?: number | null;
}) {
  const tooOld = useStale(asOf, refreshS);
  const old = stale || tooOld;
  const head = <span style={rowWrap}>{asOf && <AsOf at={asOf} old={old} testId={testId} />}{actions}</span>;
  return (
    <Section title={title} actions={head} testId={testId}
      style={{ minWidth: 0, opacity: old ? 0.7 : 1 }} bodyStyle={{ display: "grid", gap: SPACE.md, minWidth: 0 }}>
      {children}
    </Section>
  );
}

/** AA-1300: a card of the Now tab, which has to fit one screen: no header band, the title and its note on one line with
 *  the "as of" chip and the actions. */
export function CompactCard({ title, note, testId, asOf, refreshS, actions, children }: {
  title: string; note?: ReactNode; testId: string; asOf?: string | null; refreshS?: number | null;
  actions?: ReactNode; children?: ReactNode;
}) {
  const old = useStale(asOf, refreshS);
  return (
    <Section testId={testId} style={{ minWidth: 0, opacity: old ? 0.7 : 1 }}
      bodyStyle={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: SPACE.sm, padding: `${SPACE.sm} ${SPACE.lg}` }}>
      <div style={rowWrap}>
        <h2 style={{ margin: 0, fontSize: TYPE.h3, fontWeight: 600, color: K.ink }}>{title}</h2>
        {note}
        <span style={{ ...rowWrap, marginLeft: "auto" }}>
          {asOf && <AsOf at={asOf} old={old} testId={testId} />}{actions}
        </span>
      </div>
      {children}
    </Section>
  );
}

/** The grey chip of a signal with no source yet, with the reason as its title (never green). */
export function NotMeasured({ reason, testId }: { reason?: string | null; testId?: string }) {
  const t = useST();
  return (
    <span data-testid={testId} title={reason ?? undefined} style={{ display: "inline-flex", gap: SPACE.xs, alignItems: "center" }}>
      <Badge tone="neutral" dot={false}>{t("notMeasured")}</Badge>
      {reason && <span style={small}>{reason}</span>}
    </span>
  );
}

/** A section that did not answer: its reason in place of its body. */
export function SectionDown({ section, testId }: { section: Sec<unknown> | null | undefined; testId?: string }) {
  const t = useST();
  if (section?.status === "not_measured") return <NotMeasured reason={section.reason} testId={testId} />;
  return (
    <div data-testid={testId} style={small}>
      <Badge tone="neutral" dot={false}>{t("unavailable")}</Badge>{" "}
      {section?.message ?? section?.reason ?? ""}
    </div>
  );
}

/** Renders the body only for a section that answered "ok". */
export function WhenUp<T>({ section, testId, children }: {
  section: Sec<T> | null | undefined; testId?: string; children: (data: T) => ReactNode;
}) {
  if (sectionDown(section) || section?.data === undefined) return <SectionDown section={section} testId={testId} />;
  return <>{children(section.data)}</>;
}

export function LevelBadge({ level, children }: { level: string | null | undefined; children: ReactNode }) {
  return <Badge tone={levelTone(level) as Tone}>{children}</Badge>;
}

/** AA-1141 (WCAG 2.2 AA 1.4.1): a level is never said by colour alone. A short glyph with the level in words for
 *  screen readers and as a tooltip, placed next to every value that is coloured by its level. */
export function LevelGlyph({ level }: { level: string | null | undefined }) {
  const t = useST();
  const tone = levelTone(level);
  if (tone !== "danger" && tone !== "warning") return null;
  const word = tone === "danger" ? t("lvCrit") : t("lvWarn");
  // The glyph scales with the value it sits next to (any TYPE step): a relative size, 85% of the parent's (= 0.85em).
  return (
    <span role="img" aria-label={word} title={word} style={{ marginRight: SPACE.xs, fontSize: "85%" }}>
      {tone === "danger" ? "✖" : "▲"}
    </span>
  );
}

/** A colour for a value next to a level (ink when fine or unknown). */
export function levelColor(level: string | null | undefined): string {
  const tone = levelTone(level);
  if (tone === "danger") return K.danger;
  return tone === "warning" ? K.amber : K.ink;
}

/** A multi-select chip row (nothing chosen = all). `onChange` gets a function of the CURRENT list (read from the URL
 *  when the change is written), not a list built from this render's `value`: two quick clicks then both count. */
export function ChipFilter({ label, options, value, onChange, testId }: {
  label: string; options: { value: string; label: string; count?: number }[]; value: string[];
  onChange: (update: (current: string[]) => string[]) => void; testId: string;
}) {
  const flip = (v: string) => onChange((cur) => flipChip(cur, v));
  return (
    <span role="group" aria-label={label} style={rowWrap} data-testid={testId}>
      <span style={small}>{label}</span>
      {options.map((o) => (
        <ChipButton key={o.value} size="sm" selected={value.includes(o.value)} onClick={() => flip(o.value)}>
          {o.label}{o.count != null ? ` ${o.count}` : ""}
        </ChipButton>
      ))}
    </span>
  );
}

/** "Sort by" select for a list; value "col:dir". */
export function SortSelect({ label, options, value, onChange }: {
  label: string; options: { value: string; label: string }[]; value: string; onChange: (v: string) => void;
}) {
  return (
    <Select size="sm" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}
      options={options} style={{ width: "auto" }} />
  );
}

/** The sort options of a column list: each column ascending and descending. */
export function sortOptions(cols: { col: string; label: string }[]): { value: string; label: string }[] {
  return cols.flatMap((c) => [{ value: `${c.col}:desc`, label: `${c.label} ↓` }, { value: `${c.col}:asc`,
    label: `${c.label} ↑` }]);
}

/** Long text (an alarm description, an ops check message) clamped to `lines` lines with a "Show more" toggle that
 *  appears only when the text is cut; the server never cuts it mid-word. `label` is a small caption before the text
 *  (outside text: "As written by the CloudWatch alarm"). */
export function ClampText({ text, lines = 3, label, testId }: {
  text: string; lines?: number; label?: string | null; testId?: string;
}) {
  const t = useST();
  const ref = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  const [cut, setCut] = useState(false);
  useLayoutEffect(() => {
    const el = ref.current;
    if (el && !open) setCut(el.scrollHeight > el.clientHeight + 1);
  }, [text, open, lines]);
  const clamp = open ? {} : { display: "-webkit-box", WebkitLineClamp: lines, WebkitBoxOrient: "vertical" as const,
    overflow: "hidden" };
  return (
    <span style={{ display: "grid", gap: SPACE["2xs"], minWidth: 0 }} data-testid={testId}>
      {label && <span style={{ ...small, fontStyle: "italic" }}>{label}</span>}
      <span ref={ref} style={{ ...small, overflowWrap: "anywhere", ...clamp }}>{text}</span>
      {(cut || open) && (
        <span><LinkButton size="sm" tone="muted" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          {open ? t("showLess") : t("showMore")}</LinkButton></span>
      )}
    </span>
  );
}
