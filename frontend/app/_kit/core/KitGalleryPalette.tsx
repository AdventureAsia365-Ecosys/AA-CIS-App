// UI kit core (root ADR 0016). Canonical: AA-CIS-App frontend/app/_kit/core. Edit only there; copies are checked byte for byte (kit.lock.json).
"use client";
// app/_kit/core/KitGalleryPalette.tsx
// AA-1293 / AA-1294 — the gallery entry "command-palette": the CommandPalette and the list of shortcuts, in a shell of
// their own (embedded, so its keys do nothing: open both with the buttons). Invented data only. The demo sources: tours
// (two letters answer late, so an answer to older words can be seen to stay away), suppliers (an "@" is refused, a "*"
// brings a notice) and guides (fails on "offline").

import { useMemo, useRef, useState, type ReactNode } from "react";
import { CalendarPlus, FileText, Map as MapIcon } from "lucide-react";
import { Button } from "./Buttons";
import { CommandPalette, type PaletteRow, type PaletteSource } from "./CommandPalette";
import { Input } from "./FormControls";
import { GALLERY_PALETTE_MESSAGES } from "./kitGalleryPalette.messages";
import { ShellFrame, useShell } from "./ShellFrame";
import { K, RADIUS, SPACE, TYPE } from "./tokens";
import { useT } from "./useI18n";
import { usePaletteActions, useShortcuts } from "./useShortcuts";

type EntryFrame = (p: { id: string; title: string; children: ReactNode }) => ReactNode;

const LATE_MS = 900;       // technical-constant: the late answer of the demo search
const DEBOUNCE_MS = 200;   // technical-constant: the typing pause of the demo
const TEST_IDS = {
  dialog: "kit-gallery-palette", input: "kit-gallery-palette-box", row: "kit-gallery-palette-row",
  status: "kit-gallery-palette-status", refusal: "kit-gallery-palette-refusal", notice: "kit-gallery-palette-notice",
};
const TOURS = ["Lantern Valley Walk", "Lantern River by Boat, the Long Way Round with Two Nights on the Island",
  "Misty Ridge Cycle"];
const SUPPLIERS = ["Lantern House", "Coral Bay Kayaks"];

const named = (names: readonly string[], term: string, more: Partial<PaletteRow>): PaletteRow[] =>
  names.filter((n) => n.toLowerCase().includes(term.toLowerCase()))
    .map((label) => ({ key: label, label, href: `#${label}`, ...more }));

function useDemoSources(): PaletteSource[] {
  const t = useT(GALLERY_PALETTE_MESSAGES);
  return useMemo(() => [
    { id: "tours", title: t("tours"), search: async (term) => {
      if (term.length === 2) await new Promise((done) => setTimeout(done, LATE_MS));
      return { rows: named(TOURS, term, { sub: t("country"), icon: <MapIcon size={16} /> }) };
    } },
    { id: "suppliers", title: t("suppliers"), search: async (term) => {
      if (term.includes("@")) return { refusal: t("refusal") };
      return { rows: named(SUPPLIERS, term, {}), notice: term.includes("*") ? t("notice") : undefined };
    } },
    { id: "guides", title: t("guides"), search: async (term) => {
      if (term === "offline") throw new Error("offline");
      return { rows: [] };
    } },
  ], [t]);
}

/** The page inside the demo shell: it registers what works on it, like a page of an app. */
function DemoPage({ onDone }: { onDone: (what: string) => void }) {
  const t = useT(GALLERY_PALETTE_MESSAGES);
  const shell = useShell();
  const note = useRef<HTMLInputElement>(null);
  usePaletteActions([
    { id: "new-trip", label: t("newTrip"), icon: <CalendarPlus size={16} />, keywords: ["add"], run: () => onDone(t("newTrip")) },
    { id: "note", label: t("note"), run: () => note.current?.focus() },
  ]);
  useShortcuts([
    { id: "next", keys: "j", label: t("next"), group: t("records"), run: () => onDone(t("next")) },
    { id: "previous", keys: "k", label: t("previous"), group: t("records"), run: () => onDone(t("previous")) },
    { id: "menu", keys: "[", label: t("menu"), group: t("page"), run: () => onDone(t("menu")) },
    { id: "save", keys: "Mod+S", label: t("save"), group: t("page"), run: () => onDone(t("save")) },
  ]);
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center" }}>
      <span data-kit-gallery-state="palette-open">
        <Button testId="kit-gallery-palette-open" onClick={shell?.openPalette}>{t("openPalette")}</Button>
      </span>
      <span data-kit-gallery-state="shortcuts-open">
        <Button variant="secondary" testId="kit-gallery-shortcuts-open" onClick={shell?.openShortcuts}>{t("openShortcuts")}</Button>
      </span>
      <Input ref={note} aria-label={t("noteLabel")} placeholder={t("noteLabel")} data-testid="kit-gallery-palette-note"
        style={{ width: 200 }} />
    </div>
  );
}

export function PaletteEntry({ Entry }: { Entry: EntryFrame }) {
  const t = useT(GALLERY_PALETTE_MESSAGES);
  const sources = useDemoSources();
  const [done, setDone] = useState("");
  const pages: PaletteRow[] = [
    { key: "trips", label: t("pageTrips"), href: "#trips", icon: <FileText size={16} /> },
    { key: "clients", label: t("pageClients"), href: "#clients", icon: <FileText size={16} />, keywords: [t("pageClientsWords")] },
  ];
  return (
    <Entry id="command-palette" title={t("entry")}>
      <div style={{ height: 180, border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, overflow: "hidden" }}>
        <ShellFrame embedded sidebar={null} sidebarId="kit-gallery-palette-sidebar" mainId="kit-gallery-palette-main"
          mainStyle={{ padding: SPACE.lg }}
          palette={(c) => (
            <CommandPalette open={c.paletteOpen} onClose={c.closePalette} pages={pages} sources={sources} minChars={2}
              debounceMs={DEBOUNCE_MS} maxLength={40} onNavigate={(row) => setDone(row.label)}
              words={{ placeholder: t("placeholder"), label: t("label") }} testIds={TEST_IDS} />
          )}>
          <DemoPage onDone={setDone} />
          <p data-testid="kit-gallery-palette-done" style={{ margin: `${SPACE.md} 0 0`, fontSize: TYPE.small, color: K.muted }}>
            {t("done", done || t("nothing"))}
          </p>
        </ShellFrame>
      </div>
    </Entry>
  );
}
