// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/DensitySwitch.tsx
// AA-1295 — the switch between the two densities, placed beside the language and theme choices. Two icon buttons with
// a name and a tooltip each, the look of LangSwitch; each is 30 x 26 px (WCAG 2.5.8 asks 24). Controlled: an app passes
// `useDensity(itsStore)`.

import { Rows2, Rows4 } from "lucide-react";
import { DENSITIES, type Density } from "./density";
import { KIT_MESSAGES } from "./kit.messages";
import { K, SPACE, alpha } from "./tokens";
import { useT } from "./useI18n";

const OPTION = {
  comfortable: { label: "densityComfortable", Icon: Rows2 },
  compact: { label: "densityCompact", Icon: Rows4 },
} as const;

export function DensitySwitch({ density, onChange, testId = "density-switch" }: {
  density: Density;
  onChange: (next: Density) => void;
  testId?: string;
}) {
  const t = useT(KIT_MESSAGES);
  return (
    <div
      role="group"
      aria-label={t("density")}
      data-testid={testId}
      style={{
        display: "inline-flex", alignItems: "center", gap: SPACE["2xs"], padding: SPACE["2xs"], borderRadius: 8,
        border: `1px solid ${K.line}`, background: K.bg,
      }}
    >
      {DENSITIES.map((d) => {
        const active = d === density;
        const { label, Icon } = OPTION[d];
        return (
          <button
            key={d}
            type="button"
            onClick={() => onChange(d)}
            aria-pressed={active}
            aria-label={t(label)}
            title={t(label)}
            data-density-option={d}
            style={{
              display: "inline-flex", alignItems: "center", justifyContent: "center", width: 30, height: 26, padding: 0,
              borderRadius: 6, border: "none", cursor: "pointer",
              background: active ? alpha(K.accent, 16) : "transparent",
              color: active ? K.ink : K.muted,
            }}
          >
            <Icon size={14} aria-hidden />
          </button>
        );
      })}
    </div>
  );
}
