"use client";
// app/_kit/SidebarApps.tsx
// AA-883 (S241 admin console): the other apps of the ecosystem (lib/apps.ts), each in a new tab, with an icon of its own
// so the icon rail tells them apart. AA-1297: it stands in the `sidebarFoot` slot of the kit AppShell, above Collapse,
// so it is always in view and keeps its title; a titled section of the kit menu folds, an untitled one has no name.
//
// AA-1390 (root ADR 0025 decision 6): Booking shows how many items wait there for the signed-in person, the kit total of
// the same rows Today shows (lib/peerRows.ts). The sidebar is on every page, so it never asks: it shows the answer Today
// already has in this tab (no number before that), "–" when that answer is not known, never a guessed 0.

import { useId } from "react";
import { ArrowUpRight, CalendarCheck, Map as MapIcon } from "lucide-react";
import { APP_LINKS, type AppId, type AppLink } from "@/lib/apps";
import { bookingTotal } from "@/lib/peerRows";
import { K, SPACE, TYPE } from "./core/tokens";
import { useT } from "./core/useI18n";
import { SHELL_MESSAGES } from "./shell.messages";
import { useTodayPeers } from "./useTodayPeers";

const APPS = {
  booking: { label: "appBookingLabel", hint: "appBookingHint", icon: <CalendarCheck size={16} /> },
  tripplanner: { label: "appTripplannerLabel", hint: "appTripplannerHint", icon: <MapIcon size={16} /> },
} as const satisfies Record<AppId, unknown>;

export function SidebarApps() {
  const t = useT(SHELL_MESSAGES);
  const titleId = useId();
  const inBooking = bookingTotal(useTodayPeers(false));
  return (
    <div role="group" aria-labelledby={titleId} data-testid="sidebar-apps" style={{ display: "flex", flexDirection: "column", gap: SPACE["2xs"] }}>
      <div data-kit-nav="label">
        <div id={titleId} data-kit-nav="row" style={TITLE_STYLE}>{t("appsTitle")}</div>
      </div>
      {APP_LINKS.map((a) => <AppRow key={a.id} app={a} waiting={a.id === "booking" ? inBooking : undefined} />)}
    </div>
  );
}

/** One app. `waiting`: its number for this person; null = not known ("–"), undefined = no number. */
function AppRow({ app, waiting }: { app: AppLink; waiting?: number | null }) {
  const t = useT(SHELL_MESSAGES);
  const { label: labelKey, hint, icon } = APPS[app.id];
  const label = t(labelKey);
  const name = waiting === undefined ? label : waiting === null ? t("appCountUnknown", label) : t("appCount", label, waiting);
  return (
    <a
      href={app.href}
      target="_blank"
      rel="noopener noreferrer"
      title={t(hint)}
      aria-label={t("opensNewTab", name)}
      data-kit-nav="row"
      data-testid={`sidebar-app-${app.id}`}
      style={{ textDecoration: "none", color: K.sideText2, fontSize: TYPE.small, fontWeight: 500 }}
    >
      <span style={{ flexShrink: 0, opacity: 0.75, display: "flex" }}>{icon}</span>
      <span data-kit-nav="label" style={{ flex: 1, minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
        {label}
      </span>
      <span data-kit-nav="label" aria-hidden="true" style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: SPACE.sm }}>
        {waiting !== undefined && (
          <span data-testid={`sidebar-app-count-${app.id}`} style={{ fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>
            {waiting ?? "–"}
          </span>
        )}
        <ArrowUpRight size={12} style={{ opacity: 0.6 }} />
      </span>
    </a>
  );
}

/** The look of the kit's section titles (core/NavGroup.tsx). */
const TITLE_STYLE: React.CSSProperties = {
  fontSize: TYPE.caption, textTransform: "uppercase", letterSpacing: "0.04em", color: K.sideText2, fontWeight: 600,
};
