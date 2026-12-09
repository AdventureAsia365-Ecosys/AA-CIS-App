// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/FilterChips.tsx
// AA-1235 (S300 UI audit P2-02) — the active filters of a list as removable chips, plus a neutral "Clear filters":
// a filter that is on is never invisible, even when its control sits in the phone filter sheet. The FilterBar draws
// them from its URL state (filterState.ts); a page with its own filter state can draw them too.
//
// Markup: a list named "Active filters"; each chip is one button whose visible text is "Label: value" and whose name
// is "Remove Label: value" (the visible words are inside the name, axe label-content-name-mismatch). "Clear filters"
// is a muted text button, never red: clearing filters loses nothing.

import { X } from "lucide-react";
import type { CSSProperties } from "react";
import { LinkButton, Pressable } from "./Buttons";
import { chipText, type FilterChip } from "./filterState";
import { KIT_MESSAGES } from "./kit.messages";
import { K, TYPE, RADIUS, sans, SPACE } from "./tokens";
import { useT } from "./useI18n";

const CHIP: CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  gap: SPACE.xs,
  maxWidth: "100%",
  minHeight: 28,
  padding: `${SPACE["2xs"]} ${SPACE.sm} ${SPACE["2xs"]} ${SPACE.md}`,
  borderRadius: RADIUS.pill,
  border: `1px solid ${K.accentBorder}`,
  background: K.accentTint,
  color: K.ink,
  fontSize: TYPE.caption,
  fontWeight: 500,
  fontFamily: sans,
};

export function FilterChips({
  chips,
  onRemove,
  onClear,
  testId = "kit-filter-chips",
}: {
  chips: Pick<FilterChip, "id" | "label" | "value">[];
  onRemove: (id: string) => void;
  /** "Clear filters" after the chips; omit it when the page shows its own clear button. */
  onClear?: () => void;
  testId?: string;
}) {
  const t = useT(KIT_MESSAGES);
  if (chips.length === 0) return null;
  return (
    <div data-testid={testId} style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: SPACE.sm, minWidth: 0 }}>
      <ul aria-label={t("activeFilters")}
        style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, minWidth: 0, listStyle: "none", margin: 0, padding: 0 }}>
        {chips.map((c) => {
          const text = chipText(c);
          return (
            <li key={c.id} style={{ display: "inline-flex", minWidth: 0, maxWidth: "100%" }}>
              <Pressable display="inline" onClick={() => onRemove(c.id)} aria-label={t("removeFilter", text)} title={t("removeFilter", text)}
                data-kit-filter-chip={c.id} style={CHIP}>
                <span style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  <span style={{ color: K.muted }}>{c.label}:</span> {c.value}
                </span>
                <X size={12} aria-hidden style={{ flexShrink: 0, color: K.muted }} />
              </Pressable>
            </li>
          );
        })}
      </ul>
      {onClear && (
        <LinkButton tone="muted" size="sm" onClick={onClear} testId={`${testId}-clear`}>
          {t("resetFilters")}
        </LinkButton>
      )}
    </div>
  );
}
