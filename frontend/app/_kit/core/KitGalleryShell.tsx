// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitGalleryShell.tsx
// AA-1297 — the gallery entry "side-nav": the SideNav in an embedded ShellFrame, with every kind of item, both slots, a
// folded section with work waiting and a section at the bottom. Collapse it for the icon rail (the state
// `side-nav-rail` of the pixel baselines); the choice is the app's own, so a real sidebar around the gallery follows.

import type { ReactNode } from "react";
import {
  BookOpen, CalendarCheck, CircleCheck, FileText, Globe, House, Inbox, MapPin, Menu, Settings,
} from "lucide-react";
import { IconButton } from "./Buttons";
import { GALLERY_SHELL_MESSAGES } from "./kitGalleryShell.messages";
import { ShellFrame } from "./ShellFrame";
import { SideNav } from "./SideNav";
import type { ShellSection } from "./sideNav";
import { K, RADIUS, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";

type EntryFrame = (p: { id: string; title: string; children: ReactNode }) => ReactNode;

function useDemoSections(): ShellSection[] {
  const t = useT(GALLERY_SHELL_MESSAGES);
  return [
    { id: "home", label: null, items: [{ id: "home", href: "#kit-gallery-home", label: t("home"), icon: <House size={16} /> }] },
    { id: "tours", label: t("tours"), items: [
      { id: "browse", href: "#kit-gallery-browse", label: t("browse"), icon: <BookOpen size={16} />, trailing: "312", countLabel: t("onSale", "312") },
      { id: "review", href: "#kit-gallery-review", label: t("review"), icon: <CircleCheck size={16} />, count: 12, countLabel: t("waiting", "12") },
      { id: "places", href: "#kit-gallery-places", label: t("places"), icon: <MapPin size={16} /> },
    ] },
    { id: "partners", label: t("partners"), items: [
      { id: "requests", href: "#kit-gallery-requests", label: t("requests"), icon: <Inbox size={16} />, count: 120, countLabel: t("waiting", "99+") },
      { id: "agreements", href: "#kit-gallery-agreements", label: t("agreements"), icon: <FileText size={16} />, count: 3, countLabel: t("waiting", "3") },
    ] },
    { id: "apps", label: null, items: [
      { id: "planner", href: "#kit-gallery-planner", label: t("planner"), icon: <CalendarCheck size={16} />, open: "app" },
      { id: "website", href: "#kit-gallery-website", label: t("website"), icon: <Globe size={16} />, open: "tab" },
    ] },
    { id: "settings", label: null, atBottom: true, items: [
      { id: "settings", href: "#kit-gallery-settings", label: t("settings"), icon: <Settings size={16} /> },
    ] },
  ];
}

/** A slot's two lines of text; the rail has no room for them. */
function SlotText({ name, detail }: { name: string; detail: string }) {
  return (
    <div data-kit-nav="label" style={{ padding: `${SPACE.sm} ${SPACE.md}`, borderRadius: RADIUS.md, background: K.sidePanel, color: K.sideTitle, fontSize: TYPE.small }}>
      <div style={{ fontWeight: 600 }}>{name}</div>
      <div style={{ fontSize: TYPE.caption, color: K.sideText2 }}>{detail}</div>
    </div>
  );
}

function SideNavDemo() {
  const t = useT(GALLERY_SHELL_MESSAGES);
  const sections = useDemoSections();
  return (
    <div data-kit-gallery-state="side-nav-rail" style={{ height: 760, border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, overflow: "hidden" }}>
      <ShellFrame
        embedded
        sidebarId="kit-gallery-side-nav-drawer"
        mainId="kit-gallery-side-nav-main"
        mainStyle={{ padding: SPACE.lg, fontSize: TYPE.small, color: K.body }}
        sidebar={
          <SideNav
            label={t("title")}
            navScope="kit-gallery"
            brand={{ href: "#kit-gallery-home", name: t("name"), detail: t("detail"), label: t("brand") }}
            sections={sections}
            activeId="review"
            top={<SlotText name={t("agency")} detail={t("agencyDetail")} />}
            foot={<SlotText name={t("staff")} detail={t("staffDetail")} />}
            testIds={{ side: "kit-gallery-side-nav", collapse: "kit-gallery-side-nav-collapse" }}
          />
        }
        topbar={(c) => (
          <div style={{ padding: SPACE.sm, borderBottom: `1px solid ${K.line}`, background: K.card }}>
            <IconButton label={t("openMenu")} onClick={c.openDrawer} aria-controls={c.sidebarId} aria-expanded={c.drawerOpen}>
              <Menu size={16} />
            </IconButton>
          </div>
        )}
      >
        {t("body")}
      </ShellFrame>
    </div>
  );
}

export function SideNavEntry({ Entry }: { Entry: EntryFrame }) {
  const t = useT(GALLERY_SHELL_MESSAGES);
  return (
    <Entry id="side-nav" title={t("title")}>
      <SideNavDemo />
    </Entry>
  );
}
