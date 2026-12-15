"use client";
// app/admin/aa-content/AaContentEditor.tsx
// AA-977 (CRM-B5, slice S3) — the editor drawer of one AA content group: the English and Vietnamese copies side by
// side (one item per locale, joined by group_key), each with its draft form, a plain preview, the actions and the
// version history.
//
// API (CIS BFF → api/routers/admin_aa_content.py; every write sends the item's updated_at as expected_updated_at):
//   GET    /api/admin/aa-content/groups/{group_key}      both locales with every version
//   POST   /api/admin/aa-content                          add the missing locale (same kind and group_key)
//   PUT    /api/admin/aa-content/{id}/draft               save the draft (full replace; starts draft n+1 after a publish)
//   DELETE /api/admin/aa-content/{id}/draft?expected_updated_at=   discard the draft (refused for a never-published item)
//   POST   /api/admin/aa-content/{id}/publish|retire|restore      admin only (master.admin)
// Refusals: 422 {code, field} next to the field (visa_needs_official_link on body_markdown), 409 stale = "someone
// else saved" with a Reload button, other 409s as their detail.
//
// The preview is plain text (escaped by React, whitespace kept): no markdown renderer is added for one page. The
// visa guidance mirrors services/aa_content/validate.py so the writer sees the problem before an admin publishes.
// Controls follow the display role (can()); the backend re-checks every call.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ChevronDown, ChevronRight, RefreshCw } from "lucide-react";
import { useRef, useState } from "react";
import {
  Badge,
  Button,
  ConfirmModal,
  Drawer,
  ErrorState,
  K,
  RADIUS,
  SkeletonBar,
  apiGet,
  mono,
  sans,
  useAdminIdentity,
  useCanWrite,
  useFormat,
  useT,
  useToast,
  Input, Textarea,
  ChipButton, Pressable, useConfirm, SPACE, TYPE,
} from "../../_kit";
import { can } from "@/lib/rbac";
import {
  AA_CONTENT_API,
  BODY_MAX,
  LOCALES,
  aaCall,
  appliesFromForm,
  baselineVersion,
  countryLabel,
  countryOptions,
  formFromVersion,
  formProblems,
  isDirty,
  pendingDraftLabel,
  stateBadge,
  visaSectionsWithoutLink,
  type AaForm,
  type AaGroup,
  type AaItem,
  type AaLocale,
  type AaPublishResult,
  type AaResult,
  type AaVersion,
} from "@/lib/aaContent";
import { HandOver, SentWarning } from "../_components/HandOver";
import { AC } from "./messages";
import { useAaText } from "./useAaText";

// ── small building blocks (shared with AaContentConsole.tsx) ───────────────────────────────────────────────────────

export const fieldStyle: React.CSSProperties = {
  fontSize: TYPE.body, padding: `${SPACE.sm} ${SPACE.sm}`, border: `1px solid ${K.line}`, borderRadius: RADIUS.sm, background: K.card,
  color: K.ink, width: "100%", boxSizing: "border-box", fontFamily: sans, minHeight: 36,
};

export const noteStyle: React.CSSProperties = { fontSize: TYPE.caption, color: K.muted, lineHeight: 1.5, fontFamily: sans };

export function Field({ label, htmlFor, hint, error, children }: {
  label: string; htmlFor: string; hint?: React.ReactNode; error?: string | null; children: React.ReactNode;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, minWidth: 0 }}>
      <label htmlFor={htmlFor} style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink3 }}>{label}</label>
      {children}
      {error ? <span role="alert" style={{ fontSize: TYPE.caption, color: K.danger }}>{error}</span>
        : hint ? <span style={{ fontSize: TYPE.caption, color: K.muted }}>{hint}</span> : null}
    </div>
  );
}

export function InlineError({ message, action }: { message: string; action?: React.ReactNode }) {
  return (
    <div role="alert" style={{
      display: "flex", gap: SPACE.sm, alignItems: "flex-start", padding: `${SPACE.sm} ${SPACE.sm}`, borderRadius: RADIUS.md,
      background: K.dangerSoft, color: K.danger, fontSize: TYPE.small, lineHeight: 1.45, fontFamily: sans, flexWrap: "wrap",
    }}>
      <AlertTriangle size={14} style={{ flexShrink: 0, marginTop: SPACE["2xs"] }} />
      <span style={{ color: K.ink, overflowWrap: "anywhere", flex: "1 1 200px", minWidth: 0 }}>{message}</span>
      {action}
    </div>
  );
}

// ── the drawer ──────────────────────────────────────────────────────────────────────────────────────────────────

export const groupKeyOf = (groupKey: string) => ["aa-content-group", groupKey] as const;

export default function AaContentEditor({ groupKey, onClose, onChanged }: {
  groupKey: string; onClose: () => void; onChanged: () => void;
}) {
  const t = useT(AC);
  const tx = useAaText();
  const qc = useQueryClient();
  const role = useAdminIdentity().role;
  const canWrite = can(role, "content.write");
  const canAdmin = can(role, "master.admin");
  // content_ids with unsaved edits: read only when the drawer is closed (a ref, so typing re-renders nothing here).
  const dirty = useRef<Set<string>>(new Set());
  const { confirm, confirmDialog } = useConfirm();   // AA-1217: unsaved-changes confirm in the kit, not the browser

  const group = useQuery({
    queryKey: groupKeyOf(groupKey),
    queryFn: () => apiGet<AaGroup>(`${AA_CONTENT_API}/groups/${encodeURIComponent(groupKey)}`),
    retry: false,
  });

  const reload = () => {
    dirty.current.clear();
    void qc.invalidateQueries({ queryKey: groupKeyOf(groupKey) });
    onChanged();
  };
  const changed = (item: AaItem) => {
    dirty.current.delete(item.content_id);
    // Put the answer in place at once (the panel remounts on the new updated_at), then refetch the list.
    qc.setQueryData<AaGroup>(groupKeyOf(groupKey), (g) => g && {
      ...g, items: g.items.some((x) => x.content_id === item.content_id)
        ? g.items.map((x) => (x.content_id === item.content_id ? item : x))
        : [...g.items, item],
    });
    onChanged();
  };
  const close = async () => {
    if (dirty.current.size && !(await confirm({ title: t("unsavedClose"), consequence: t("unsavedConsequence"),
      confirmLabel: t("discardChanges"), destructive: true }))) return;
    onClose();
  };

  const items = group.data?.items ?? [];
  const first = items[0];

  return (
    <Drawer open onClose={close} width={1120}
      title={
        <span style={{ display: "inline-flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
          <span>{groupKey}</span>
          {first && <Badge tone="purple" dot={false}>{tx.kind[first.kind] ?? first.kind}</Badge>}
        </span>
      }>
      <div data-testid="aa-content-editor" style={{ display: "flex", flexDirection: "column", gap: SPACE.md }}>
        {!canWrite && (
          <div style={noteStyle}>{t("readOnly")}</div>
        )}
        {group.isLoading ? (
          <SkeletonBar w="100%" h={240} />
        ) : group.error ? (
          <ErrorState message={(group.error as Error).message || t("groupError")} onRetry={reload} />
        ) : (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 420px), 1fr))", gap: SPACE.md }}>
            {LOCALES.map((loc) => {
              const item = items.find((x) => x.locale === loc);
              if (item) {
                return (
                  <LocalePanel key={`${item.content_id}:${item.updated_at}`} item={item} canWrite={canWrite}
                    canAdmin={canAdmin} onChanged={changed} onReload={reload}
                    onDirty={(d) => { if (d) dirty.current.add(item.content_id); else dirty.current.delete(item.content_id); }} />
                );
              }
              return first ? (
                <MissingLocale key={loc} locale={loc} sibling={first} canWrite={canWrite} onCreated={changed} />
              ) : null;
            })}
          </div>
        )}
      </div>
      {confirmDialog}
    </Drawer>
  );
}

// ── one locale ──────────────────────────────────────────────────────────────────────────────────────────────────

type Pending = null | "save" | "discard" | "publish" | "retire" | "restore";
type Confirm = null | "discard" | "publish" | "retire" | "restore";

function LocalePanel({ item, canWrite, canAdmin, onChanged, onReload, onDirty }: {
  item: AaItem; canWrite: boolean; canAdmin: boolean; onChanged: (item: AaItem) => void; onReload: () => void;
  onDirty: (dirty: boolean) => void;
}) {
  const t = useT(AC);
  const tx = useAaText();
  const { formatDateTime } = useFormat();
  const toast = useToast();
  const baseVersion = baselineVersion(item);
  const [base] = useState<AaForm>(() => formFromVersion(baseVersion));
  const [form, setForm] = useState<AaForm>(base);
  const [preview, setPreview] = useState(false);
  const [pending, setPending] = useState<Pending>(null);
  const [confirm, setConfirm] = useState<Confirm>(null);
  const [refusal, setRefusal] = useState<{ message: string; code: string | null; field: string | null } | null>(null);

  const retired = item.state === "retired";
  const editable = canWrite && !retired;
  const draft = item.versions.find((v) => v.status === "draft") ?? null;
  const dirty = isDirty(form, base);
  const problems = formProblems(form, tx.words);
  const visaGaps = item.kind === "prep_pack" ? visaSectionsWithoutLink(form.body_markdown) : [];
  const nextVersion = draft ? draft.version : (item.versions[0]?.version ?? 0) + 1;
  const id = item.content_id;
  const locale = item.locale.toUpperCase();

  const edit = (patch: Partial<AaForm>) => {
    const next = { ...form, ...patch };
    setForm(next);
    onDirty(isDirty(next, base));
    if (refusal?.field) setRefusal(null);
  };

  const run = async <T,>(what: Exclude<Pending, null>, call: () => Promise<AaResult<T>>, done: (body: T) => void) => {
    setPending(what);
    setRefusal(null);
    const r = await call();
    setPending(null);
    setConfirm(null);
    if (!r.ok) {
      setRefusal({ message: r.message, code: r.code, field: r.field });
      return;
    }
    done(r.body);
  };

  const expected = { expected_updated_at: item.updated_at };
  const save = () => run<AaItem>("save",
    () => aaCall("PUT", `/${id}/draft`, {
      title: form.title.trim(), body_markdown: form.body_markdown, applies_to: appliesFromForm(form), ...expected,
    }, tx.words),
    (next) => { toast.success(t("savedDraft", locale, next.draft_version ?? nextVersion)); onChanged(next); });
  const discard = () => run<AaItem>("discard",
    () => aaCall("DELETE", `/${id}/draft?expected_updated_at=${encodeURIComponent(item.updated_at)}`, undefined, tx.words),
    (next) => { toast.success(t("discarded", locale)); onChanged(next); });
  const publish = () => run<AaPublishResult>("publish", () => aaCall("POST", `/${id}/publish`, expected, tx.words),
    (res) => { toast.success(t("publishedToast", locale, String(res.item.published_version))); onChanged(res.item); });
  const retire = () => run<AaItem>("retire", () => aaCall("POST", `/${id}/retire`, expected, tx.words),
    (next) => { toast.success(t("retiredToast", locale)); onChanged(next); });
  const restore = () => run<AaItem>("restore", () => aaCall("POST", `/${id}/restore`, expected, tx.words),
    (next) => { toast.success(t("restoredToast", locale)); onChanged(next); });

  const fieldError = (field: string) => (refusal?.field === field ? refusal.message : null);
  const badge = stateBadge(item, tx.words);
  const pendingLabel = pendingDraftLabel(item, tx.words);
  const canSave = editable && dirty && !Object.keys(problems).length && !pending;
  const canPublish = canAdmin && !retired && !!draft && !dirty && !pending;
  const fid = (name: string) => `aa-${id}-${name}`;

  return (
    <section data-testid={`aa-content-panel-${item.locale}`} style={{
      border: `1px solid ${K.line}`, borderRadius: RADIUS.lg, padding: `${SPACE.md} ${SPACE.md}`, display: "flex",
      flexDirection: "column", gap: SPACE.md, minWidth: 0,
    }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: SPACE.sm, flexWrap: "wrap" }}>
        <h3 style={{ margin: 0, fontSize: TYPE.body, fontWeight: 700, color: K.ink, fontFamily: sans }}>
          {tx.locale[item.locale as AaLocale] ?? item.locale}
        </h3>
        <span style={{ display: "inline-flex", gap: SPACE.xs, flexWrap: "wrap" }}>
          <Badge tone={badge.tone}>{badge.label}</Badge>
          {pendingLabel && <Badge tone="warning" dot={false}>{pendingLabel}</Badge>}
        </span>
      </div>

      {retired && (
        <div style={noteStyle}>
          {t("retiredNote", formatDateTime(item.retired_at))}{canAdmin ? t("restoreToEdit") : ""}
        </div>
      )}
      {editable && !draft && item.versions.length > 0 && (
        <div style={noteStyle}>
          {t("publishedNote", item.versions[0].version, nextVersion)}
        </div>
      )}

      <Field label={t("fieldTitle")} htmlFor={fid("title")} error={(dirty && problems.title) || fieldError("title")}>
        <Input id={fid("title")} type="text" autoComplete="off" value={form.title} readOnly={!editable}
          onChange={(e) => edit({ title: e.target.value })} style={fieldStyle} maxLength={400} />
      </Field>

      <Field label={t("text")} htmlFor={fid("body")}
        error={problems.body_markdown ?? fieldError("body_markdown")}
        hint={t("textHint", form.body_markdown.length.toLocaleString("en"), BODY_MAX.toLocaleString("en"))}>
        <div style={{ display: "flex", gap: SPACE.xs }} role="tablist" aria-label={t("textView")}>
          <Button size="sm" variant={preview ? "ghost" : "secondary"} onClick={() => setPreview(false)}>{t("write")}</Button>
          <Button size="sm" variant={preview ? "secondary" : "ghost"} onClick={() => setPreview(true)}>{t("preview")}</Button>
        </div>
        {preview ? (
          <div data-testid="aa-content-preview" style={{
            ...fieldStyle, whiteSpace: "pre-wrap", overflowWrap: "anywhere", minHeight: 260, maxHeight: 480,
            overflowY: "auto", lineHeight: 1.55, background: K.bg,
          }}>
            {form.body_markdown || <span style={{ color: K.muted }}>{t("empty")}</span>}
          </div>
        ) : (
          <Textarea id={fid("body")} value={form.body_markdown} readOnly={!editable} rows={14}
            onChange={(e) => edit({ body_markdown: e.target.value })}
            style={{ ...fieldStyle, fontFamily: mono, fontSize: TYPE.small, lineHeight: 1.5, resize: "vertical", minHeight: 260 }} />
        )}
      </Field>

      {item.kind === "prep_pack" && (
        visaGaps.length ? (
          <div role="status" style={{
            display: "flex", gap: SPACE.sm, padding: `${SPACE.sm} ${SPACE.sm}`, borderRadius: RADIUS.md, background: K.amberSoft,
            fontSize: TYPE.small, lineHeight: 1.45, color: K.ink,
          }}>
            <AlertTriangle size={14} style={{ flexShrink: 0, marginTop: SPACE["2xs"], color: K.amber }} />
            <span style={{ overflowWrap: "anywhere" }}>
              {t("visaMissing", visaGaps[0], visaGaps.length > 1 ? t("andMore", visaGaps.length - 1) : "")}
            </span>
          </div>
        ) : (
          <div style={noteStyle}>{t("visaRule")}</div>
        )
      )}

      <Field label={t("countries")} htmlFor={fid("countries")} error={fieldError("applies_to.country_codes")}
        hint={form.country_codes.length ? null : t("noCountries")}>
        <div id={fid("countries")} role="group" aria-label={t("countries")} style={{ display: "flex", gap: SPACE.xs, flexWrap: "wrap" }}>
          {countryOptions(form.country_codes, tx.lang).map((c) => {
            const on = form.country_codes.includes(c.code);
            return (
              <ChipButton key={c.code} size="sm" selected={on} disabled={!editable}
                onClick={() => edit({
                  country_codes: on ? form.country_codes.filter((x) => x !== c.code) : [...form.country_codes, c.code],
                })}>
                {c.name}
              </ChipButton>
            );
          })}
        </div>
      </Field>

      <Field label={t("tours")} htmlFor={fid("tours")}
        error={problems["applies_to.tours"] ?? fieldError("applies_to.tours")}
        hint={t("toursHint")}>
        <Textarea id={fid("tours")} value={form.tours_text} readOnly={!editable} rows={2}
          onChange={(e) => edit({ tours_text: e.target.value })}
          style={{ ...fieldStyle, fontFamily: mono, fontSize: TYPE.small, resize: "vertical" }} />
      </Field>

      {refusal && !refusal.field && (
        <InlineError message={refusal.message}
          action={refusal.code === "stale" ? (
            <Button size="sm" variant="secondary" onClick={onReload}><RefreshCw size={12} /> {t("reload")}</Button>
          ) : undefined} />
      )}
      {refusal?.field && refusal.field !== "title" && refusal.field !== "body_markdown"
        && !refusal.field.startsWith("applies_to") && <InlineError message={refusal.message} />}

      {(canWrite || canAdmin) && (
        <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap", alignItems: "center" }}>
          {editable && (
            <Button variant="primary" size="sm" onClick={() => void save()} disabled={!canSave}>
              {pending === "save" ? t("saving") : draft ? t("saveDraftV", draft.version) : t("saveAsDraftV", nextVersion)}
            </Button>
          )}
          {editable && dirty && (
            <Button variant="ghost" size="sm" onClick={() => { setForm(base); onDirty(false); setRefusal(null); }}
              disabled={!!pending}>
              {t("undo")}
            </Button>
          )}
          {editable && draft && item.published_version != null && (
            <Button variant="ghost" size="sm" onClick={() => setConfirm("discard")} disabled={!!pending}>
              {t("discardDraft")}
            </Button>
          )}
          {canAdmin && !retired && draft && (
            <Button variant="secondary" size="sm" onClick={() => setConfirm("publish")} disabled={!canPublish}
              title={dirty ? t("saveFirst") : undefined}>
              {t("publishV", draft.version)}
            </Button>
          )}
          {canAdmin && !retired && (
            <Button variant="danger" size="sm" onClick={() => setConfirm("retire")} disabled={!!pending}>{t("retire")}</Button>
          )}
          {canAdmin && retired && (
            <Button variant="secondary" size="sm" onClick={() => setConfirm("restore")} disabled={!!pending}>{t("restore")}</Button>
          )}
          {canAdmin && !retired && draft && dirty && <span style={noteStyle}>{t("saveBeforePublish")}</span>}
        </div>
      )}
      <AaHandOver item={item} hasDraft={draft !== null} retired={retired} canAdmin={canAdmin} dirty={dirty}
        idle={pending === null} onChanged={onChanged} />

      <History versions={item.versions} />

      <ConfirmModal open={confirm === "discard"} onClose={() => setConfirm(null)} onConfirm={() => void discard()}
        busy={pending === "discard"} destructive title={t("discardTitle", String(draft?.version ?? ""))}
        confirmLabel={t("discardDraft")}
        body={t("discardBody", locale, String(item.published_version ?? ""))} />
      <ConfirmModal open={confirm === "publish"} onClose={() => setConfirm(null)} onConfirm={() => void publish()}
        busy={pending === "publish"} title={t("publishTitle", locale, String(draft?.version ?? ""))} confirmLabel={t("publish")}
        body={item.published_version != null
          ? t("publishBodyNext", String(draft?.version ?? ""), item.published_version)
          : t("publishBodyFirst")} />
      <ConfirmModal open={confirm === "retire"} onClose={() => setConfirm(null)} onConfirm={() => void retire()}
        busy={pending === "retire"} destructive title={t("retireTitle", locale)} confirmLabel={t("retire")}
        body={t("retireBody")} />
      <ConfirmModal open={confirm === "restore"} onClose={() => setConfirm(null)} onConfirm={() => void restore()}
        busy={pending === "restore"} title={t("restoreTitle", locale)} confirmLabel={t("restore")}
        body={t("restoreBody")} />
    </section>
  );
}

// ── version history ─────────────────────────────────────────────────────────────────────────────────────────────

/** AA-1407 PR 3: a writer who may not publish AA content (master.admin) sends the draft for approval (Send while it
 *  is publishable, Withdraw); an administrator is warned when it changed since it was sent. Send needs a session
 *  that may write. */
function AaHandOver({ item, hasDraft, retired, canAdmin, dirty, idle, onChanged }: {
  item: AaItem; hasDraft: boolean; retired: boolean; canAdmin: boolean; dirty: boolean; idle: boolean;
  onChanged: (item: AaItem) => void;
}) {
  const mayWrite = useCanWrite("content.write");
  if (!hasDraft || retired) return null;
  const id = item.content_id;
  return (
    <div style={{ display: "grid", gap: SPACE.xs }}>
      <SentWarning mark={item.sent_for_approval} canPublish={canAdmin} testId={`aa-sent-warning-${id}`} />
      <HandOver kind="aa_content" ids={{ contentId: id }} mark={item.sent_for_approval} problem={item.send_problem}
        canSend={mayWrite && !canAdmin} dirty={dirty} idle={idle}
        onDone={(body) => onChanged((body as { item: AaItem }).item)} testId={`aa-hand-over-${id}`} />
    </div>
  );
}

function History({ versions }: { versions: AaVersion[] }) {
  const t = useT(AC);
  const tx = useAaText();
  const { formatDateTime } = useFormat();
  const [open, setOpen] = useState<number | null>(null);
  const published = versions.filter((v) => v.status === "published");
  if (!published.length) return <div style={noteStyle}>{t("neverPublished")}</div>;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
      <div style={{ fontSize: TYPE.small, fontWeight: 600, color: K.ink3 }}>{t("publishedVersions")}</div>
      {published.map((v) => {
        const isOpen = open === v.version;
        return (
          <div key={v.version} style={{ border: `1px solid ${K.line}`, borderRadius: RADIUS.md, minWidth: 0 }}>
            <Pressable aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : v.version)}
              style={{
                display: "flex", gap: SPACE.sm, alignItems: "center", padding: `${SPACE.xs} ${SPACE.sm}`, fontSize: TYPE.small, color: K.ink,
                textAlign: "left", flexWrap: "wrap",
              }}>
              {isOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
              <strong>v{v.version}</strong>
              <span style={{ color: K.muted }}>{formatDateTime(v.published_at)}</span>
              <span style={{ color: K.muted, overflowWrap: "anywhere" }}>{v.published_by}</span>
            </Pressable>
            {isOpen && (
              <div style={{ padding: `0 ${SPACE.sm} ${SPACE.sm}`, display: "flex", flexDirection: "column", gap: SPACE.xs }}>
                <div style={{ fontWeight: 600, color: K.ink, fontSize: TYPE.small }}>{v.title}</div>
                <div style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", fontSize: TYPE.small, lineHeight: 1.5, color: K.body,
                  maxHeight: 280, overflowY: "auto" }}>
                  {v.body_markdown}
                </div>
                <div style={{ ...noteStyle, fontFamily: mono, overflowWrap: "anywhere" }}>
                  {(v.applies_to.country_codes ?? []).map((code) => countryLabel(code, tx.lang)).join(", ") || t("allCountries")}
                  {" · "}{v.content_hash}
                </div>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ── the other locale, not written yet ───────────────────────────────────────────────────────────────────────────

function MissingLocale({ locale, sibling, canWrite, onCreated }: {
  locale: AaLocale; sibling: AaItem; canWrite: boolean; onCreated: (item: AaItem) => void;
}) {
  const t = useT(AC);
  const tx = useAaText();
  const toast = useToast();
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const label = tx.locale[locale];

  const create = async () => {
    if (!title.trim() || busy) return;
    setBusy(true);
    setError(null);
    // The new copy starts with the sibling's scope (countries, tours): the same pack in another language.
    const r = await aaCall<AaItem>("POST", "", {
      kind: sibling.kind, locale, group_key: sibling.group_key, title: title.trim(), body_markdown: "",
      applies_to: baselineVersion(sibling)?.applies_to ?? {},
    }, tx.words);
    setBusy(false);
    if (!r.ok) {
      setError(r.message);
      return;
    }
    toast.success(t("draftCreated", locale.toUpperCase()));
    onCreated(r.body);
  };

  return (
    <section data-testid={`aa-content-panel-${locale}`} style={{
      border: `1px dashed ${K.line}`, borderRadius: RADIUS.lg, padding: `${SPACE.md} ${SPACE.md}`, display: "flex",
      flexDirection: "column", gap: SPACE.sm, minWidth: 0,
    }}>
      <h3 style={{ margin: 0, fontSize: TYPE.body, fontWeight: 700, color: K.ink, fontFamily: sans }}>{label}</h3>
      <div style={noteStyle}>{t("noCopy", label)}</div>
      {canWrite && (
        <form onSubmit={(e) => { e.preventDefault(); void create(); }}
          style={{ display: "flex", flexDirection: "column", gap: SPACE.sm }}>
          <Field label={t("localeTitle", label)} htmlFor={`aa-missing-${locale}`}>
            <Input id={`aa-missing-${locale}`} type="text" autoComplete="off" maxLength={300} value={title}
              onChange={(e) => setTitle(e.target.value)} style={fieldStyle} />
          </Field>
          <div>
            <Button type="submit" variant="secondary" size="sm" disabled={!title.trim() || busy}>
              {busy ? t("creating") : t("createLocaleDraft", label)}
            </Button>
          </div>
          {error && <InlineError message={error} />}
        </form>
      )}
    </section>
  );
}
