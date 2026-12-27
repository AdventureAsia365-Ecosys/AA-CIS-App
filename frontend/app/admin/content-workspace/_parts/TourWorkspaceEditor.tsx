"use client";
// app/admin/content-workspace/_parts/TourWorkspaceEditor.tsx — AA-1148: the hand-made tour editor (new and existing).
//
// Tabs: Facts (FactsForm), Customer wording (the AA-1146 draft editor: save with a reason, run the checks, publish
// through the one gate), Preview (facts + the saved wording draft), History (the fact changes). Beside them: the
// required list (the publish is refused while a required item is missing), the SKU field (AA-1427, SkuPanel), the
// impact box (who a publish reaches,
// AA-1181 e), "Preview on TripPlanner" (a short-lived signed link to the tour's page before it is published, b) and the
// read-only price from Booking. The cover and the day photos come from the photo library (f); a sheet tour's cover is
// chosen among its own Drive photos (TourCoverPicker, AA-1435).
//
// Saving: a new tour is created with Create (it needs a name). A tour that was never published saves by itself 1.5 s
// after the last change ("Saving…", "Saved 10:42", "Could not save. Retry"); the save carries the time of the last
// save it knows, so a save over someone else's is refused (409 facts_changed: Reload). A published tour does not
// autosave: the person writes a reason and presses Save as draft for review; the change waits as the tour's facts
// draft (AA-1181 d, FactsDraftPanel: the diff against the live facts, Publish, Discard) and customers keep seeing the
// published facts until it is published. While a draft is open the form edits the draft.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiError, Badge, Button, Field, Input, K, PageFrame, PageHeader, ReadOnlyNote, Section, Tabs, apiGet, apiSend,
  useCanWrite, useFormat, useIsPhone, useReadOnly, useT, useToast, type Translator, SPACE, TYPE,
} from "../../../_kit";
import TourDraftEditor from "../../_components/TourDraftEditor";
import { TourCoverPicker } from "../../_components/TourCoverPicker";
import {
  CW_API, CW_PAGE, bodyOf, editorKey, emptyForm, formKey, formOf, mergePhotoInfo, noticeKeys, placeKey, savedTypeLabel,
  stateTone, tourHref, typedFromChecklist, type CheckItem, type FactsForm, type Options, type PhotoInfo,
  type PlaceMarks, type Supplier, type TourView,
} from "@/lib/contentWorkspace";
import { previewResetKey } from "@/lib/contentWorkspacePreview";
import { CW } from "../messages";
import { FactsDraftPanel } from "./FactsDraftPanel";
import { FactsForm as FactsSections } from "./FactsForm";
import { ImpactPanel } from "./ImpactPanel";
import { SkuPanel } from "./SkuPanel";
import { TripPlannerPreview } from "./TripPlannerPreview";
import { Checklist, History, PricePanel, Preview } from "./Panels";
import type { PhotoCtx } from "./ImagePicker";
import type { PlaceCtx } from "./PlacePicker";
import { stack } from "./stack";
import { useReasonRule } from "../../_components/usePageLimits";

type Status = "idle" | "saving" | "saved" | "error" | "stale";
type T = Translator<typeof CW.en>;
const AUTOSAVE_MS = 1500;   // UI pacing of the autosave (not a policy value)

function useOptions() {
  return useQuery({ queryKey: ["content-workspace-options"], retry: false,
    queryFn: () => apiGet<Options>(`${CW_API}/options`) });
}

function useSuppliers(q: string, country: string) {
  return useQuery({
    queryKey: ["content-workspace-suppliers", q, country],
    queryFn: () => apiGet<{ available: boolean; items: Supplier[] }>(
      `${CW_API}/suppliers?limit=200${q.trim() ? `&q=${encodeURIComponent(q.trim())}` : ""}`
      + `${country ? `&country=${country}` : ""}`),
    retry: false,
  });
}

export default function TourWorkspaceEditor({ tourId }: { tourId: string | null }) {
  const t = useT(CW);
  const tour = useQuery({
    queryKey: ["content-workspace-tour", tourId],
    enabled: !!tourId,
    queryFn: () => apiGet<TourView>(`${CW_API}/tours/${encodeURIComponent(tourId ?? "")}`),
    retry: false,
  });
  if (tourId && tour.isError) {
    return <PageFrame><p style={{ color: K.danger }}>{(tour.error as Error)?.message || t("loadError")}</p></PageFrame>;
  }
  if (tourId && !tour.data) return <PageFrame><p style={{ color: K.muted }}>…</p></PageFrame>;
  // a new / published / discarded facts draft reloads the form from the API (the draft's facts, else the live ones)
  return <Editor key={editorKey(tourId, tour.data)} tourId={tourId} view={tour.data ?? null} />;
}

type Toast = ReturnType<typeof useToast>;
type Saved = { at?: string; key: string };

const initialSaved = (view: TourView | null): Saved => ({
  at: view?.facts.saved_at, key: formKey(view ? formOf(view.facts) : emptyForm()),
});

/** The toast of a refused facts save: a live tour must keep its required list complete (409 required_missing, the
 *  checklist names the items); any other refusal shows the API's message. */
function saveErrorText(e: unknown, t: T): string {
  if (e instanceof ApiError && e.code === "required_missing") return t("liveIncomplete");
  return (e as Error).message;
}

/** Save the facts of an existing tour (autosave or with a reason). The save carries the time of the last save it
 *  knows (expected_saved_at); a 409 means someone else saved in between. */
function useFactsSaver(tourId: string | null, view: TourView | null, form: FactsForm, toast: Toast, t: T) {
  const qc = useQueryClient();
  const [status, setStatus] = useState<Status>("idle");
  const [saved, setSaved] = useState<Saved>(() => initialSaved(view));
  const save = useCallback(async (withReason?: string): Promise<boolean> => {
    if (!tourId) return false;
    const key = formKey(form);
    setStatus("saving");
    try {
      const res = await apiSend<{ saved_at: string }>(`${CW_API}/tours/${encodeURIComponent(tourId)}/facts`, {
        method: "PUT", body: { ...bodyOf(form), expected_saved_at: saved.at ?? null, reason: withReason ?? null },
      });
      setSaved((old) => ({ at: res.saved_at ?? old.at, key }));
      setStatus("saved");
      void qc.invalidateQueries({ queryKey: ["content-workspace-tour", tourId] });
      void qc.invalidateQueries({ queryKey: ["content-workspace-history", tourId] });
      return true;
    } catch (e) {
      const stale = e instanceof ApiError && e.code === "facts_changed";
      setStatus(stale ? "stale" : "error");
      if (!stale) toast.error(saveErrorText(e, t), 5000);
      return false;
    }
  }, [form, qc, saved.at, t, toast, tourId]);
  return { status, setStatus, saved, dirty: formKey(form) !== saved.key, save };
}

function useAutosave(enabled: boolean, save: () => Promise<boolean>) {
  useEffect(() => {
    if (!enabled) return undefined;
    const timer = setTimeout(() => void save(), AUTOSAVE_MS);
    return () => clearTimeout(timer);
  }, [enabled, save]);
}

function statusLine(status: Status, dirty: boolean, isNew: boolean, at: string | undefined, t: T,
  fmt: (d: string) => string): string {
  if (status === "saving") return t("saving");
  if (status === "error") return t("saveFailed");
  if (dirty && !isNew) return t("unsaved");
  return at ? t("saved", fmt(at)) : "";
}

function Editor({ tourId, view }: { tourId: string | null; view: TourView | null }) {
  const t = useT(CW);
  const toast = useToast();
  const { formatDateTime } = useFormat();
  const [form, setForm] = useState<FactsForm>(() => (view ? formOf(view.facts) : emptyForm()));
  const [reason, setReason] = useState("");
  const saver = useFactsSaver(tourId, view, form, toast, t);
  // AA-1215: content.write AND a session that may change data: a read-only session (view-as, read-only role, Dev E2E)
  // gets the editor read-only, no autosave and no create.
  const writer = useCanWrite("content.write");
  const readOnly = !writer || (view !== null && !view.editable);
  const autosave = !!tourId && !readOnly && !view?.reason_required;
  useAutosave(autosave && saver.dirty && saver.status !== "stale", saver.save);
  const create = useCreate(form, saver.setStatus, toast);
  const set = (patch: Partial<FactsForm>) => setForm((f) => ({ ...f, ...patch }));
  const title = form.name.trim() || (tourId ? t("untitled") : t("newTitle"));
  const line = statusLine(saver.status, saver.dirty, !tourId, saver.saved.at, t, formatDateTime);
  return (
    <PageFrame>
      <PageHeader breadcrumbs={[{ label: t("back"), href: CW_PAGE }]}
        title={<span style={{ overflowWrap: "anywhere" }}>{title}</span>}
        description={<HeaderStatus view={view} line={line} failed={saver.status === "error"}
          onRetry={() => void saver.save()} />} />
      <Notices view={view} writer={writer} status={saver.status} />
      <DraftBlock view={view} />
      <Layout aside={<Aside view={view} writer={writer} dirty={saver.dirty} />}>
        <EditorTabs tourId={tourId} title={title} form={form} set={set} readOnly={readOnly}
          tourTypeLabel={savedTypeLabel(view)} view={view} />
        <SaveBar tourId={tourId} view={view} readOnly={readOnly} form={form} dirty={saver.dirty} status={saver.status}
          reason={reason} setReason={setReason} onCreate={() => void create()}
          onSave={(r) => void saver.save(r).then((ok) => { if (ok) setReason(""); })} />
      </Layout>
    </PageFrame>
  );
}

/** The facts draft of a published tour (AA-1181 d), when one waits for review. */
function DraftBlock({ view }: { view: TourView | null }) {
  if (!view?.facts_draft) return null;
  return <FactsDraftPanel tourId={view.tour_id} draft={view.facts_draft} twoPerson={view.facts_two_person} />;
}

function useCreate(form: FactsForm, setStatus: (s: Status) => void, toast: Toast) {
  const t = useT(CW);
  const qc = useQueryClient();
  const router = useRouter();
  return async () => {
    setStatus("saving");
    try {
      const res = await apiSend<{ tour_id: string }>(`${CW_API}/tours`, { method: "POST", body: bodyOf(form) });
      toast.success(t("created"), 3000);
      void qc.invalidateQueries({ queryKey: ["content-workspace-tours"] });
      router.replace(tourHref(res.tour_id));
    } catch (e) {
      setStatus("error");
      toast.error((e as Error).message, 5000);
    }
  };
}

function HeaderStatus({ view, line, failed, onRetry }: {
  view: TourView | null; line: string; failed: boolean; onRetry: () => void;
}) {
  const t = useT(CW);
  return (
    <span style={{ display: "inline-flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
      {view && <Badge tone={stateTone(view.state)}>{t(`state_${view.state}` as const)}</Badge>}
      {line && <span data-testid="cw-save-status" style={{ fontSize: TYPE.caption, color: K.muted }}>{line}</span>}
      {failed && <Button size="sm" variant="ghost" onClick={onRetry}>{t("retry")}</Button>}
    </span>
  );
}

function Layout({ aside, children }: { aside: React.ReactNode; children: React.ReactNode }) {
  const phone = useIsPhone();
  return (
    <div style={{ display: "grid", gap: SPACE.lg, alignItems: "start",
      gridTemplateColumns: phone ? "minmax(0, 1fr)" : "minmax(0, 1fr) 300px" }}>
      <div style={{ minWidth: 0, ...stack(12) }}>{children}</div>
      <aside style={{ minWidth: 0, ...stack(12) }}>{aside}</aside>
    </div>
  );
}

function Aside({ view, writer, dirty }: { view: TourView | null; writer: boolean; dirty: boolean }) {
  const t = useT(CW);
  if (!view) {
    return <Section title={t("required")}><p style={{ margin: 0, fontSize: TYPE.small, color: K.muted }}>{t("createHint")}</p>
    </Section>;
  }
  return (
    <>
      <Checklist items={view.checklist} completeness={view.completeness} />
      <ImpactPanel tourId={view.tour_id} state={view.state} />
      {/* AA-1427: keyed by the saved SKU, so a save (or another person's) resets the field */}
      <SkuPanel key={view.sku ?? ""} tourId={view.tour_id} current={view.sku ?? null} active={view.active !== false} />
      {/* keyed by the last save: a new save makes an issued link stale on TripPlanner, so the panel drops it */}
      <TripPlannerPreview key={previewResetKey(view)} view={view} writer={writer} dirty={dirty} />
      <PricePanel price={view.from_price} />
      {/* AA-1435: a sheet tour's cover is chosen among its Drive photos (a hand-made tour's in the Facts tab) */}
      {view.entry_origin !== "manual" && <TourCoverPicker tourId={view.tour_id} />}
    </>
  );
}

function tabItems(tourId: string | null, t: T) {
  const none = !tourId;
  return [{ key: "facts", label: t("tabFacts") },
    { key: "wording", label: t("tabWording"), disabled: none, title: none ? t("wordingFirst") : undefined },
    { key: "preview", label: t("tabPreview") },
    { key: "history", label: t("tabHistory"), disabled: none }];
}

/** The supplier picker's list: null when Booking's list cannot be read (the picker says so). */
function pickerList(data: { available: boolean; items: Supplier[] } | undefined): Supplier[] | null {
  if (!data) return [];
  return data.available ? data.items : null;
}

/** The day cards' shared place picker state (AA-1181 c): the settings, the tour's country, and what is known about
 *  each place name (picked / typed in this session; typed per the API's required list). */
function usePlaceCtx(options: Options | undefined, country: string, checklist: CheckItem[] | undefined): PlaceCtx {
  const [marks, setMarks] = useState<PlaceMarks>({});
  const serverTyped = useMemo(() => typedFromChecklist(checklist), [checklist]);
  const mark = useCallback((name: string, kind: "catalog" | "typed") =>
    setMarks((m) => ({ ...m, [placeKey(name)]: kind })), []);
  return { picker: options?.place_picker, country, marks, serverTyped, mark };
}

/** The image picker's shared state (AA-1181 f): the settings, the tour's country, and what is known about each photo
 *  id (the tour's picks from the API, then every library result seen in this session). */
function usePhotoCtx(options: Options | undefined, country: string,
  images: Record<string, PhotoInfo> | null | undefined): PhotoCtx {
  const [seen, setSeen] = useState<Record<string, PhotoInfo>>({});
  const info = useMemo(() => mergePhotoInfo(mergePhotoInfo({}, images), seen), [images, seen]);
  const remember = useCallback((items: PhotoInfo[]) => setSeen((s) => mergePhotoInfo(s, items)), []);
  const countryName = options?.countries.find((c) => c.iso2 === country)?.name ?? "";
  return { options: options?.images, country, countryName, info, remember };
}

function EditorTabs({ tourId, title, form, set, readOnly, tourTypeLabel, view }: {
  tourId: string | null; title: string; form: FactsForm; set: (p: Partial<FactsForm>) => void; readOnly: boolean;
  tourTypeLabel?: string | null; view: TourView | null;
}) {
  const t = useT(CW);
  const [tab, setTab] = useState("facts");
  const [supplierQuery, setSupplierQuery] = useState("");
  const options = useOptions();
  const sup = useSuppliers(supplierQuery, form.country);
  const placeCtx = usePlaceCtx(options.data, form.country, view?.checklist);
  const photoCtx = usePhotoCtx(options.data, form.country, view?.images);
  const id = tourId ?? "";
  const panes: Record<string, () => React.ReactNode> = {
    facts: () => (
      <FactsSections form={form} set={set} options={options.data} suppliers={pickerList(sup.data)}
        supplierQuery={supplierQuery} setSupplierQuery={setSupplierQuery} readOnly={readOnly}
        tourTypeLabel={tourTypeLabel} linkedSupplier={view?.supplier ?? null} placeCtx={placeCtx}
        photoCtx={photoCtx} />),
    wording: () => <Wording tourId={id} twoPerson={options.data?.two_person_publish === true} />,
    preview: () => <Preview tourId={tourId} form={form} />,
    history: () => <History tourId={id} />,
  };
  return (
    <>
      <Tabs active={tab} onChange={setTab} variant="underline" ariaLabel={title} testId="cw-tabs"
        tabs={tabItems(tourId, t)} />
      {panes[tab]()}
    </>
  );
}

function Notices({ view, writer, status }: { view: TourView | null; writer: boolean; status: Status }) {
  const t = useT(CW);
  const sessionReadOnly = useReadOnly();
  const box: React.CSSProperties = { border: `1px solid ${K.line}`, borderRadius: 8, padding: `${SPACE.sm} ${SPACE.md}`,
    marginBottom: SPACE.md, fontSize: TYPE.small, background: K.panel, color: K.ink };
  return (
    <>
      {status === "stale" && (
        <div role="alert" style={{ ...box, borderColor: K.dangerBorder, background: K.dangerSoft }}>
          {t("staleSave")} <Button size="sm" variant="secondary" onClick={() => window.location.reload()}>
            {t("reload")}</Button>
        </div>
      )}
      {/* AA-1215: in a read-only session (not a reader role) the kit line says why, not "your role". */}
      {noticeKeys(view, writer).map((key) => <div key={key} style={box}>
        {key === "readOnlyRole" && sessionReadOnly ? <ReadOnlyNote testId="cw-read-only-session" /> : t(key)}</div>)}
    </>
  );
}

function SaveBar({ tourId, view, readOnly, form, dirty, status, reason, setReason, onCreate, onSave }: {
  tourId: string | null; view: TourView | null; readOnly: boolean; form: FactsForm; dirty: boolean; status: Status;
  reason: string; setReason: (r: string) => void; onCreate: () => void; onSave: (reason: string) => void;
}) {
  const t = useT(CW);
  const rule = useReasonRule();
  if (readOnly) return null;
  if (!tourId) {
    return (
      <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
        <span data-testid="cw-create">
          <Button variant="primary" disabled={!form.name.trim() || status === "saving"} onClick={onCreate}>
            {status === "saving" ? t("creating") : t("create")}
          </Button>
        </span>
        <span style={{ fontSize: TYPE.caption, color: K.muted }}>{t("createHint")}</span>
      </div>
    );
  }
  if (!view?.reason_required) return null;
  return (
    <div style={stack(8)}>
      <Field label={t("reason")} hint={`${t("reasonHint")}. ${rule.range}`}>
        <Input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} style={{ width: "100%" }} />
      </Field>
      <div>
        <Button variant="primary" disabled={!dirty || !rule.ok(reason) || status === "saving"}
          onClick={() => onSave(reason.trim())}>{t("saveDraft")}</Button>
      </div>
    </div>
  );
}

function Wording({ tourId, twoPerson }: { tourId: string; twoPerson: boolean }) {
  const t = useT(CW);
  return (
    <Section title={t("tabWording")} description={t("wordingIntro")} testId="cw-wording">
      {twoPerson && <p style={{ fontSize: TYPE.small, color: K.ink3, margin: `0 0 ${SPACE.sm}` }}>{t("twoPerson")}</p>}
      <TourDraftEditor tourId={tourId} fallback={<p style={{ color: K.muted }}>{t("loadError")}</p>} />
    </Section>
  );
}
