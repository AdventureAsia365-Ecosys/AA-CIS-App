"use client";
// app/admin/photos/SourcesPanel.tsx — AA-1413 (CIS 541): the "Sources" tab of Content › Photos. The Google Drive folders
// the nightly photo sync reads (shared.drive_source): each with its country, kind, the counts of its last read (photos
// in Drive, distinct by md5, skipped items by reason, photos waiting for the next run), the photos stored, the files gone
// from Drive, the last error and the latest job. "Add source" opens a drawer: paste a Drive link, Preview (a read-only
// walk: can the system open it, depth, folders / photos / sheets, skipped by reason, child folders), pick the country
// and kind, Save. No deploy. Sync now queues one photo_sync job for that source. Writes need photos.bulk (admin,
// content_lead); others see the list only (the backend refuses too).
// API: GET /admin/photos/sources, POST /admin/photos/sources/preview, POST /admin/photos/sources,
// PATCH /admin/photos/sources/{id}, POST /admin/photos/sources/{id}/sync.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Badge, Button, Callout, CountrySelect, DataTable, DateText, Drawer, Field, Input, K, LinkButton, Section, Select,
  SPACE, TYPE, mono, useT, useToast, type ColumnDef, type Tone,
} from "../../_kit";
import { SP } from "./SourcesPanel.messages";

type Counts = {
  folders?: number; photos?: number; distinct_md5?: number; sheets?: number; max_depth?: number; complete?: boolean;
  downloaded?: number; reused?: number; unchanged?: number; deferred?: number; gone?: number; errors?: number;
  skipped?: Record<string, number>;
};
export type DriveSource = {
  id: string; country_iso2: string; country: string; drive_id: string; label: string; kind: string;
  supplier_hint: string | null; active: boolean; last_walk_at: string | null; last_ok_at: string | null;
  last_error: string | null; counts: Counts; photos_stored: number; photos_gone: number; photos_error: number;
  job_id: string | null; job_status: string | null; url: string;
};
type Child = { id: string; name: string; source_id: string | null };
type Preview = {
  drive_id: string; readable: boolean; message?: string | null; name?: string; is_folder?: boolean;
  existing?: { id: string; label: string } | null; suggested_country_iso2?: string | null;
  suggested_kind?: string | null; folders?: number; photos?: number; distinct_md5?: number; sheets?: number;
  max_depth?: number; complete?: boolean; skipped?: Record<string, number>; children?: Child[];
  children_total?: number;
};

const BASE = "/api/admin/photos";
const KINDS = ["auto", "tour_folders", "place_library", "sheets", "root"] as const;
const KIND_LABEL: Record<string, "kindAuto" | "kindTourFolders" | "kindPlaceLibrary" | "kindSheets" | "kindRoot"> = {
  auto: "kindAuto", tour_folders: "kindTourFolders", place_library: "kindPlaceLibrary", sheets: "kindSheets",
  root: "kindRoot",
};
type ReasonKey = "reasonVideo" | "reasonDoc" | "reasonSheet" | "reasonDesktopIni" | "reasonOther" | "reasonOversize" |
  "reasonDecode" | "reasonDepth" | "reasonLoop" | "reasonShortcut" | "reasonElsewhere" | "reasonDuplicate" |
  "reasonDeferred";
const REASON_LABEL: Record<string, ReasonKey> = {
  video: "reasonVideo", doc: "reasonDoc", sheet: "reasonSheet", desktop_ini: "reasonDesktopIni", other: "reasonOther",
  oversize: "reasonOversize", decode_error: "reasonDecode", depth_limit: "reasonDepth", shortcut_loop: "reasonLoop",
  shortcut_unreadable: "reasonShortcut", shortcut_elsewhere: "reasonElsewhere", duplicate_item: "reasonDuplicate",
  deferred_cap: "reasonDeferred",
};
const JOB_TONE: Record<string, Tone> = { succeeded: "success", failed: "danger", queued: "warning", running: "info" };

async function call<T>(method: string, path: string, body?: unknown):
  Promise<{ ok: true; body: T } | { ok: false; status: number; message: string }> {
  try {
    const r = await fetch(`${BASE}${path}`, {
      method, headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    const json = await r.json().catch(() => null);
    if (r.ok) return { ok: true, body: json as T };
    const detail = (json as { detail?: unknown } | null)?.detail;
    const message = typeof detail === "string" ? detail
      : detail && typeof detail === "object" && "message" in detail ? String((detail as { message: unknown }).message)
        : String(r.status);
    return { ok: false, status: r.status, message };
  } catch (e) {
    return { ok: false, status: 0, message: (e as Error).message || "Network error" };
  }
}

function Skipped({ skipped }: { skipped?: Record<string, number> }) {
  const t = useT(SP);
  const entries = Object.entries(skipped ?? {}).filter(([, n]) => n > 0);
  if (!entries.length) return null;
  return (
    <span style={{ display: "inline-flex", flexWrap: "wrap", gap: SPACE.xs }}>
      {entries.map(([reason, n]) => (
        <Badge key={reason} tone={reason === "depth_limit" || reason === "decode_error" ? "warning" : "neutral"}
               dot={false}>
          {REASON_LABEL[reason] ? t(REASON_LABEL[reason]) : reason} {n}
        </Badge>
      ))}
    </span>
  );
}

function SourcesTable({ sources, mayBulk, busy, onSync, onToggle }: {
  sources: DriveSource[]; mayBulk: boolean; busy: string | null; onSync: (s: DriveSource) => void;
  onToggle: (s: DriveSource) => void;
}) {
  const t = useT(SP);
  const num = (v: React.ReactNode, color?: string) => <span style={{ fontFamily: mono, color }}>{v}</span>;
  const columns = useMemo<ColumnDef<DriveSource, unknown>[]>(() => [
    { id: "label", header: t("colLabel"), accessorKey: "label", cell: ({ row }) => {
      const s = row.original;
      return (
        <div style={{ minWidth: 220 }}>
          <div style={{ fontWeight: 600, color: K.ink }}>{s.label}</div>
          <div style={{ fontSize: TYPE.caption, color: K.muted }}>
            <a href={s.url} target="_blank" rel="noreferrer" style={{ color: K.accentDeep, textDecoration: "underline" }}>
              {t("openInDrive")}
            </a>
            {s.supplier_hint ? ` · ${s.supplier_hint}` : ""}
          </div>
        </div>
      );
    } },
    { id: "country", header: t("colCountry"), accessorKey: "country" },
    { id: "kind", header: t("colKind"), accessorKey: "kind",
      cell: ({ row }) => <Badge tone="neutral" dot={false}>{KIND_LABEL[row.original.kind] ? t(KIND_LABEL[row.original.kind]) : row.original.kind}</Badge> },
    { id: "photos", header: t("colPhotos"), accessorFn: (s) => s.counts.photos ?? -1, cell: ({ row }) => {
      const c = row.original.counts;
      if (c.photos === undefined) return num("—");
      return (
        <div>
          {num(`${c.photos} (${c.distinct_md5 ?? 0})`)}
          {c.complete === false && <div><Badge tone="warning">{t("incomplete")}</Badge></div>}
        </div>
      );
    } },
    { id: "stored", header: t("colStored"), accessorKey: "photos_stored", cell: ({ row }) => {
      const s = row.original;
      return (
        <div>
          {num(s.photos_stored)}
          {s.photos_gone > 0 && <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("gone", s.photos_gone)}</div>}
          {(s.counts.deferred ?? 0) > 0 &&
            <div style={{ fontSize: TYPE.caption, color: K.amber }}>{t("deferred", s.counts.deferred ?? 0)}</div>}
        </div>
      );
    } },
    { id: "skipped", header: t("skippedLine"), enableSorting: false,
      cell: ({ row }) => <Skipped skipped={row.original.counts.skipped} /> },
    { id: "lastWalk", header: t("colLastWalk"), accessorKey: "last_walk_at", cell: ({ row }) => {
      const s = row.original;
      return (
        <div style={{ maxWidth: 260 }}>
          {s.last_walk_at ? <DateText value={s.last_walk_at} withTime /> : <span style={{ color: K.muted }}>{t("never")}</span>}
          {s.job_status && (
            <div><Badge tone={JOB_TONE[s.job_status] ?? "neutral"}>{s.job_status}</Badge>{" "}
              {s.job_id && <a href={`/admin/jobs?job=${s.job_id}`} style={{ fontSize: TYPE.caption, color: K.accentDeep,
                textDecoration: "underline" }}>{t("job")}</a>}
            </div>
          )}
          {s.last_error && (
            <div title={s.last_error} style={{ color: K.danger, fontFamily: mono, fontSize: TYPE.caption,
              overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {t("lastError")}: {s.last_error}
            </div>
          )}
        </div>
      );
    } },
    { id: "state", header: t("colState"), accessorKey: "active",
      cell: ({ row }) => <Badge tone={row.original.active ? "success" : "neutral"}>{row.original.active ? t("active") : t("inactive")}</Badge> },
    ...(mayBulk ? [{ id: "actions", header: t("colActions"), enableSorting: false,
      cell: ({ row }: { row: { original: DriveSource } }) => {
        const s = row.original;
        const running = s.job_status === "queued" || s.job_status === "running";
        return (
          <div style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap" }}>
            <Button size="sm" variant="primary" disabled={busy === s.id || running || !s.active}
                    onClick={() => onSync(s)}>{t("syncNow")}</Button>
            <Button size="sm" variant="ghost" disabled={busy === s.id} onClick={() => onToggle(s)}>
              {s.active ? t("turnOff") : t("turnOn")}
            </Button>
          </div>
        );
      } } as ColumnDef<DriveSource, unknown>] : []),
  ], [t, mayBulk, busy, onSync, onToggle]);
  return (
    <DataTable<DriveSource>
      tableId="photos-sources" data={sources} columns={columns} getRowId={(s) => s.id}
      searchable={false} paginate={false} compact emptyTitle={t("noSources")}
    />
  );
}

function PreviewResult({ preview, onUseChild }: { preview: Preview; onUseChild: (c: Child) => void }) {
  const t = useT(SP);
  if (!preview.readable) {
    return <Callout tone="danger" role="alert">{t("notReadable")} {preview.message}</Callout>;
  }
  return (
    <Section style={{ marginTop: SPACE.md }} bodyStyle={{ padding: SPACE.md }}>
      <div data-testid="sources-preview" style={{ display: "grid", gap: SPACE.xs, fontSize: TYPE.small, color: K.body }}>
        <div style={{ fontWeight: 600, color: K.ink }}>{t("readable", preview.name ?? preview.drive_id)}</div>
        {preview.existing && <Callout tone="warning">{t("alreadySource", preview.existing.label)}</Callout>}
        {preview.message && <Callout tone="warning">{preview.message}</Callout>}
        {preview.is_folder && (
          <>
            <div>{t("counts", preview.folders ?? 0, preview.photos ?? 0, preview.distinct_md5 ?? 0, preview.sheets ?? 0)}</div>
            <div data-testid="sources-preview-depth">{t("depth", preview.max_depth ?? 0)}</div>
            {preview.complete === false && (
              <Callout tone="info">
                {(preview.skipped?.depth_limit ?? 0) > 0 ? t("depthLimited", preview.skipped?.depth_limit ?? 0) : t("partial")}
              </Callout>
            )}
            {Object.keys(preview.skipped ?? {}).length > 0 && (
              <div>{t("skippedLine")}: <Skipped skipped={preview.skipped} /></div>
            )}
            {(preview.children?.length ?? 0) > 0 && (
              <details>
                <summary style={{ cursor: "pointer" }}>{t("children", preview.children_total ?? 0)}</summary>
                <ul style={{ margin: `${SPACE.xs} 0 0`, paddingLeft: SPACE.lg }}>
                  {preview.children?.map((c) => (
                    <li key={c.id} style={{ marginBottom: SPACE["2xs"] }}>
                      {c.name}{" "}
                      {c.source_id ? <Badge tone="neutral">{t("childAdded")}</Badge>
                        : <LinkButton tone="muted" weight="regular" onClick={() => onUseChild(c)}>{t("useChild")}</LinkButton>}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </>
        )}
      </div>
    </Section>
  );
}

function AddSourceDrawer({ open, onClose, onSaved }: { open: boolean; onClose: () => void; onSaved: () => void }) {
  const t = useT(SP);
  const toast = useToast();
  const linkRef = useRef<HTMLInputElement>(null);
  const [link, setLink] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [country, setCountry] = useState("");
  const [label, setLabel] = useState("");
  const [kind, setKind] = useState<string>("auto");
  const [supplier, setSupplier] = useState("");
  const [busy, setBusy] = useState<"preview" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);

  function reset() {
    setLink(""); setPreview(null); setCountry(""); setLabel(""); setKind("auto"); setSupplier(""); setError(null);
  }

  async function runPreview(value = link) {
    setBusy("preview"); setError(null); setPreview(null);
    const r = await call<Preview>("POST", "/sources/preview", { link: value.trim() });
    setBusy(null);
    if (!r.ok) { setError(t("previewFailed", r.message)); return; }
    const p = r.body;
    setPreview(p);
    if (p.readable) {
      setLabel((cur) => cur || p.name || "");
      if (p.suggested_country_iso2) setCountry((cur) => cur || p.suggested_country_iso2 || "");
      if (p.suggested_kind) setKind(p.suggested_kind);
    }
  }

  function useChild(c: Child) {
    const childLink = `https://drive.google.com/drive/folders/${c.id}`;
    setLink(childLink); setLabel(c.name); setCountry(""); setKind("auto");
    void runPreview(childLink);
  }

  async function save() {
    if (!preview?.readable) { setError(t("needPreview")); return; }
    if (!country) { setError(t("needCountry")); return; }
    setBusy("save"); setError(null);
    const r = await call<DriveSource>("POST", "/sources", {
      link: preview.drive_id, country_iso2: country, label: label.trim() || preview.name || preview.drive_id, kind,
      supplier_hint: supplier.trim() || null,
    });
    setBusy(null);
    if (!r.ok) { setError(t("saveFailed", r.message)); return; }
    toast.success(t("saved", r.body.label), 6000);
    reset();
    onSaved();
  }

  return (
    <Drawer open={open} onClose={() => { reset(); onClose(); }} width={600} title={t("drawerTitle")}
            initialFocusRef={linkRef} testId="sources-add-drawer"
            footer={
              <div style={{ display: "flex", gap: SPACE.sm, justifyContent: "flex-end" }}>
                <Button onClick={() => { reset(); onClose(); }}>{t("cancel")}</Button>
                <Button variant="primary" disabled={busy !== null || !preview?.readable || !!preview?.existing}
                        onClick={save}>{busy === "save" ? t("saving") : t("save")}</Button>
              </div>
            }>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <Field label={t("linkLabel")} hint={t("linkHint")} required>
          <div style={{ display: "flex", gap: SPACE.sm }}>
            <Input ref={linkRef} value={link} onChange={(e) => { setLink(e.target.value); setPreview(null); }}
                   placeholder="https://drive.google.com/drive/folders/…" style={{ flex: 1 }} />
            <Button onClick={() => runPreview()} disabled={busy !== null || link.trim().length < 10}>
              {busy === "preview" ? t("previewing") : t("preview")}
            </Button>
          </div>
        </Field>
        {error && <Callout tone="danger" role="alert" onDismiss={() => setError(null)}>{error}</Callout>}
        {preview && <PreviewResult preview={preview} onUseChild={useChild} />}
        {preview?.readable && !preview.existing && (
          <>
            <Field label={t("countryLabel")} required>
              <CountrySelect value={country} onChange={(e) => setCountry(e.target.value)} placeholder="—" />
            </Field>
            <Field label={t("labelLabel")} required>
              <Input value={label} maxLength={200} onChange={(e) => setLabel(e.target.value)} />
            </Field>
            <Field label={t("kindLabel")} hint={t("kindHint")}>
              <Select value={kind} onChange={(e) => setKind(e.target.value)}>
                {KINDS.map((k) => <option key={k} value={k}>{t(KIND_LABEL[k])}</option>)}
              </Select>
            </Field>
            <Field label={t("supplierLabel")} hint={t("supplierHint")}>
              <Input value={supplier} maxLength={200} onChange={(e) => setSupplier(e.target.value)} />
            </Field>
          </>
        )}
      </div>
    </Drawer>
  );
}

export function SourcesPanel({ mayBulk, country }: { mayBulk: boolean; country: string }) {
  const t = useT(SP);
  const toast = useToast();
  const tRef = useRef(t);
  useEffect(() => { tRef.current = t; }, [t]);
  const [sources, setSources] = useState<DriveSource[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => {
    const r = await call<{ sources: DriveSource[] }>("GET", "/sources");
    if (r.ok) { setSources(r.body.sources); setError(null); } else setError(tRef.current("loadFailed", r.status));
  }, []);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount, like the page's tabs
  useEffect(() => { void load(); }, [load]);

  const onSync = useCallback(async (s: DriveSource) => {
    setBusy(s.id);
    const r = await call<{ created: boolean }>("POST", `/sources/${s.id}/sync`, {});
    setBusy(null);
    if (!r.ok) { toast.error(tRef.current("syncFailed", r.message)); return; }
    if (r.body.created) toast.success(tRef.current("syncQueued", s.label), 5000);
    else toast.info(tRef.current("syncAlready", s.label), 5000);
    await load();
  }, [load, toast]);

  const onToggle = useCallback(async (s: DriveSource) => {
    setBusy(s.id);
    const r = await call<DriveSource>("PATCH", `/sources/${s.id}`, { active: !s.active });
    setBusy(null);
    if (!r.ok) { toast.error(tRef.current("changeFailed", r.message)); return; }
    await load();
  }, [load, toast]);

  const shown = (sources ?? []).filter((s) => !country || s.country === country);
  return (
    <div data-testid="photos-sources">
      <div style={{ display: "flex", gap: SPACE.md, alignItems: "flex-start", marginBottom: SPACE.md, flexWrap: "wrap" }}>
        <p style={{ margin: 0, fontSize: TYPE.small, color: K.body, flex: "1 1 360px", minWidth: 0 }}>{t("intro")}</p>
        {mayBulk && <Button variant="primary" size="sm" onClick={() => setAdding(true)}>{t("addSource")}</Button>}
      </div>
      {error && <Callout tone="danger" role="alert" style={{ marginBottom: SPACE.md }}>{error}</Callout>}
      {sources === null && !error ? <div style={{ color: K.muted, fontSize: TYPE.small }}>{t("loading")}</div>
        : <SourcesTable sources={shown} mayBulk={mayBulk} busy={busy} onSync={onSync} onToggle={onToggle} />}
      {mayBulk && <AddSourceDrawer open={adding} onClose={() => setAdding(false)}
                                   onSaved={() => { setAdding(false); void load(); }} />}
    </div>
  );
}
