"use client";
// app/admin/supply-content/SupplyContentDetail.tsx
// AA-835 — /admin/supply-content/<entity id>: one AA-Booking hotel or service as the reviewer sees it. This is the
// page catalog.v_supply_content.edit_url names (CIS 278) and Booking's "Edit in CIS" link opens.
//
//   Status         — the content status and what Booking shows now, the facts version, the Booking link
//   Draft to review — the open draft (text, photos with their rights state, the diff against the published or last
//                    reviewed version), why publish would be refused, Publish / Reject (review.act), Edit
//                    (content.write). AA-1303: in the review panel Compliance uses too, together with the published
//                    text, the photos and the facts; Previous / Next (J / K) move through the open drafts of the
//                    list the page was opened from, and a decision opens the next one
//   Published       — the version Booking shows (Republish after an unpublish / stale when allowed, Unpublish)
//   Photos          — every photo Booking sent, with its rights / copy state (publish needs "Cleared and copied")
//   Facts           — the Booking facts the draft was written from (read-only; change them in Booking)
//   History         — every version, newest first, with who wrote / reviewed it and the review note
//
// API (CIS BFF → api/routers/admin_supply_content.py; rules in services/supply_content/review.py):
//   GET  /{id}                                     detail
//   GET  ?has_draft=1&limit=200&status=&entity_type=   the open drafts, read once the detail is there
//   POST /{id}/versions                            an edit: a new human draft             content.write
//   POST /{id}/versions/{vid}/publish {note?}      approve and publish                    review.act
//   POST /{id}/versions/{vid}/reject  {note?}      reject a draft                         review.act
//   POST /{id}/unpublish                           hide it from Booking                   review.act
//   POST /{id}/draft                               queue a new LLM draft (paid, capped)   content.write
// Write controls are hidden with can() (UI only; the backend re-checks every call and the BFF refuses any write of
// the read-only viewer). No polling (S240): reload after an action, Refresh by hand.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useRef, useState, useTransition, type RefObject } from "react";
import {
  Badge,
  Button,
  K,
  Modal,
  PageHeader,
  usePageIa,
  adminHeaders,
  apiGet,
  mono,
  useAdminIdentity,
  useCanWrite,
  useFormat,
  useT,
  useToast, useUnsavedClose, PageFrame,
  Checkbox, Textarea,
  Pressable, SPACE, TYPE, type Translator,
} from "../../_kit";
import { draftChanged } from "@/lib/draftChanged";
import { can } from "@/lib/rbac";
import { neighbours } from "@/lib/reviewKeys";
import { BOOKING_ADMIN_URL } from "@/lib/apps";
import {
  MAX_DESCRIPTION_CHARS,
  STATUS_TONE,
  VERSION_TONE,
  bookingHref,
  detailHref,
  factRows,
  factText,
  filterQuery,
  filtersFromSearch,
  formFrom,
  formProblems,
  isRepublish,
  photoState,
  publishBlockers,
  queueUrl,
  supplyCall,
  versionBody,
  type Detail,
  type EditForm,
  type Entity,
  type ListFilters,
  type ListPage,
  type Media,
  type SupplyWords,
  type Version,
} from "@/lib/supplyContent";
import { supplyActions } from "@/lib/publishRefusal";
import { ApprovalNote } from "../_components/ApprovalNote";
import { mayHandOver } from "../_components/DraftSendControl";
import { HandOver, SentWarning } from "../_components/HandOver";
import { DecisionKeys } from "../_components/DecisionKeys";
import { EvidenceTarget, ReviewPanel, type EvidenceLink } from "../_components/ReviewPanel";
import { SC } from "./messages";
import { useSupplyText } from "./useSupplyText";

const CHANGES_ID = "supply-changes";
const PHOTOS_ID = "supply-photo-list";
const FACTS_ID = "supply-facts";

type Pending =
  | { kind: "publish" | "reject"; version: Version }
  | { kind: "unpublish" }
  | { kind: "draft" }
  | null;

/** AA-1127 (C1): why publishing the open draft would be refused now (empty when there is no draft). */
function draftBlockersOf(entity: Entity, draft: Version | null | undefined, media: Media[], words: SupplyWords): string[] {
  return draft ? publishBlockers(entity, draft, media, words) : [];
}
/** The Publish button's hint: the text while something blocks it, else none. */
function whenBlocked(blockers: string[], text: string): string | undefined {
  return blockers.length ? text : undefined;
}

/** S300 UI audit X-5: no in-page crumb trail; the way back is the list's nav name (the shell's IA entry of this route),
 *  with the filters it was opened with (AA-1303). */
function useSupplyListBack(fallback: string, filters: ListFilters) {
  const ia = usePageIa();
  return { href: `/admin/supply-content${filterQuery(filters)}`, label: ia?.title ?? fallback };
}

/** AA-1303: the open drafts of the list the page was opened from, and the moves between them. Read only once the detail
 *  is there (`ready`); without an answer there is no Previous / Next and the page works as before. */
function useDraftQueue(entityId: string, filters: ListFilters, ready: boolean) {
  const router = useRouter();
  const query = useSearchParams().toString();
  const [moving, startMove] = useTransition();
  const list = useQuery({
    queryKey: ["supply-content-list", "queue", filters.status, filters.type],
    queryFn: () => apiGet<ListPage>(queueUrl(filters)),
    enabled: ready,
    retry: false,
  }).data?.items;
  const { index, prev, next } = neighbours((list ?? []).map((r) => r.id), entityId);
  const go = (id: string | null) => (id === null ? null : () => startMove(() => {
    router.replace(`${detailHref(id)}${query ? `?${query}` : ""}`);
  }));
  return { position: list?.length ? { index, total: list.length } : null, onPrev: go(prev), onNext: go(next), moving };
}

type SupplyActs = ReturnType<typeof supplyActions>;

/** Unpublish of content Booking shows, or (AA-1407) who takes it off when the API would refuse this role. */
function UnpublishControl({ acts, status, label, message, onUnpublish }: {
  acts: SupplyActs; status: string; label: string; message?: string | null; onUnpublish: () => void;
}) {
  if (status !== "published" && status !== "stale") return null;
  if (acts.unpublish) return <Button size="sm" variant="danger" onClick={onUnpublish}>{label}</Button>;
  return <ApprovalNote code={acts.unpublishNote} serverMessage={message} unpublish testId="supply-unpublish-approval-note" />;
}

/** Publish again of the published version, or (AA-1407) who publishes it when the API would refuse this role. The
 *  API sends no message of its own for this flag: the note's text comes from the code. */
function RepublishControl({ acts, label, onRepublish }: { acts: SupplyActs; label: string; onRepublish: () => void }) {
  if (acts.republish) return <Button size="sm" variant="primary" onClick={onRepublish}>{label}</Button>;
  return <ApprovalNote code={acts.republishNote} testId="supply-republish-approval-note" />;
}

/** Publish of the open draft (disabled while a blocker is listed), or (AA-1407) who approves it. */
function DraftPublishButton({ acts, button, title, disabled, label, message, onPublish }: {
  acts: SupplyActs; button: RefObject<HTMLButtonElement | null>; title: string | undefined; disabled: boolean; label: string;
  message?: string | null; onPublish: () => void;
}) {
  if (!acts.publish) return <ApprovalNote code={acts.publishNote} serverMessage={message} testId="supply-approval-note" />;
  return (
    <span data-testid="supply-publish" title={title}>
      <Button ref={button} size="sm" variant="primary" disabled={disabled} onClick={onPublish}>{label}</Button>
    </span>
  );
}

/** Why the draft waits: what blocks its publish (or that nothing does), and whether it is the text that was sent. */
function DraftReasons({ draft, draftBlockers, canPublish, blockersBox }: {
  draft: Version; draftBlockers: string[]; canPublish: boolean; blockersBox: RefObject<HTMLDivElement | null>;
}) {
  return (
    <>
      <div ref={blockersBox} tabIndex={-1}><Blockers items={draftBlockers} /></div>
      <div style={{ marginTop: SPACE.sm }}>
        <SentWarning mark={draft.sent_for_approval} canPublish={canPublish} testId="supply-sent-warning" />
      </div>
    </>
  );
}

/** Publish (or who approves, said to any role the API would refuse) and Reject, with the keys that move to them: A goes to
 *  the list of blockers while Publish is off. `mayReview`: the session may write. */
function DraftDecisions({ acts, draftBlockers, blockersBox, mayReview, message, busy, onDecide }: {
  acts: SupplyActs; draftBlockers: string[]; blockersBox: RefObject<HTMLDivElement | null>; mayReview: boolean;
  message?: string | null; busy: boolean;
  onDecide: (kind: "publish" | "reject") => void;
}) {
  const t = useT(SC);
  const publish = useRef<HTMLButtonElement>(null);
  const reject = useRef<HTMLButtonElement>(null);
  return (
    <>
      {/* AA-1127 (C1): the same blockers the reasons list disable Publish (review.publish refuses them) */}
      <DraftPublishButton acts={acts} button={publish} title={whenBlocked(draftBlockers, t("publishBlockedTitle"))}
        disabled={draftBlockers.length > 0} label={t("publish")} message={message} onPublish={() => onDecide("publish")} />
      {mayReview && (
        <span data-testid="supply-reject">
          <Button ref={reject} size="sm" variant="danger" onClick={() => onDecide("reject")}>{t("reject")}</Button>
        </span>
      )}
      <DecisionKeys busy={busy}
        approve={acts.publish ? { label: t("publish"), button: publish, unlock: () => blockersBox.current } : null}
        reject={mayReview ? { label: t("reject"), button: reject } : null} />
    </>
  );
}

function NoDraft({ status }: { status: Entity["content_status"] }) {
  const t = useT(SC);
  return (
    <div style={{ ...card, color: K.muted, fontSize: TYPE.small }}>
      {t("noOpenDraft")}{status === "stale" || status === "draft" ? t("draftQueuedHint") : ""}
    </div>
  );
}

/** The sections of the page the evidence buttons lead to. */
function evidenceOf(d: Detail, t: Translator<typeof SC.en>): EvidenceLink[] {
  const changes = d.current_draft && d.diff.length > 0 ? [{ label: t("changes"), targetId: CHANGES_ID }] : [];
  return [...changes, { label: t("photos"), targetId: PHOTOS_ID }, { label: t("factsReadOnly"), targetId: FACTS_ID }];
}

export default function SupplyContentDetail({ entityId }: { entityId: string }) {
  const t = useT(SC);
  const st = useSupplyText();
  const filters = filtersFromSearch(useSearchParams().toString());
  const back = useSupplyListBack(t("title"), filters);
  const { formatDateTime } = useFormat();
  const toast = useToast();
  const qc = useQueryClient();
  const role = useAdminIdentity().role;
  const canWrite = can(role, "content.write");
  const canReview = can(role, "review.act");
  const mayReview = useCanWrite("review.act");     // AA-1303: Publish / Reject also need a session that may write
  const mayWrite = useCanWrite("content.write");   // AA-1407 PR 3: Send for approval needs a session that may write
  const [pending, setPending] = useState<Pending>(null);
  const [editing, setEditing] = useState<Version | null | "new">(null);
  const blockersBox = useRef<HTMLDivElement>(null);

  const key = ["supply-content", entityId];
  const q = useQuery({
    queryKey: key,
    queryFn: async () => {
      const r = await supplyCall<Detail>("GET", `/${encodeURIComponent(entityId)}`, undefined, adminHeaders(), st.words);
      if (!r.ok) throw Object.assign(new Error(r.message), { status: r.status });
      return r.body;
    },
    retry: false,
  });
  const queue = useDraftQueue(entityId, filters, !!q.data);
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: key });
    void qc.invalidateQueries({ queryKey: ["supply-content-list"] });
  };

  const d = q.data;
  const title = d ? (d.entity.title || d.entity.source_id) : t("title");

  if (q.isError) {
    const status = (q.error as { status?: number }).status;
    return (
      <Shell>
        <PageHeader back={back} />
        <div data-testid="supply-error" style={{ ...card, color: status === 404 ? K.body : K.danger }}>
          {status === 404 || status === 422
            ? t("notFound")
            : t("loadError", (q.error as Error).message)}
          <div style={{ marginTop: SPACE.sm }}><Link href={back.href} style={{ color: K.accentDeep }}>{t("backToList")}</Link></div>
        </div>
      </Shell>
    );
  }
  if (!d) return <Shell><PageHeader back={back} /><div style={{ ...card, color: K.muted }}>{t("loading")}</div></Shell>;

  const { entity, current_draft: draft, published, media } = d;
  // A stale entity (newer facts applied) or an unpublished one whose facts moved on can never take the same
  // version back (review.publish answers 409 outdated), so offer "Publish again" only when nothing blocks it.
  const republishBlockers = published && isRepublish(entity, published) ? publishBlockers(entity, published, media, st.words) : null;
  const republishable = republishBlockers !== null && republishBlockers.length === 0;
  const editBase = draft ?? published ?? null;
  // AA-1127 (C1): one list drives both the blockers box and the Publish button, so the page never offers what it says
  // would be refused
  const draftBlockers = draftBlockersOf(entity, draft, media, st.words);
  // AA-1407: Reject stays with review.act; Publish, Publish again and Unpublish follow the server's refusal flags
  const acts = supplyActions(canReview, d);
  const done = (what: string) => {
    // the queue as it was before the action; "Publish again" decides no draft, so it stays here
    const decidedDraft = pending !== null && "version" in pending && pending.version.id === draft?.id;
    setPending(null);
    toast.success(t("doneFor", title, what));
    refresh();
    if (decidedDraft) queue.onNext?.();
  };
  const decide = (kind: "publish" | "reject") => draft && setPending({ kind, version: draft });

  return (
    <Shell>
      <PageHeader
        title={title}
        back={back}
        description={`${st.type[entity.entity_type]}${entity.service_type ? ` · ${entity.service_type}` : ""}${entity.country_code ? ` · ${entity.country_code}` : ""}${t("bookingId", entity.source_id)}`}
        actions={
          <>
            <Button variant="secondary" size="sm" onClick={refresh} disabled={q.isFetching}>
              <RefreshCw size={13} /> {q.isFetching ? t("loading") : t("refresh")}
            </Button>
            <a href={bookingHref(BOOKING_ADMIN_URL, d.edit_in_booking_path)} target="_blank" rel="noreferrer"
               data-testid="supply-booking-link" style={linkBtn}>
              {t("editInBooking")} <ExternalLink size={12} />
            </a>
          </>
        }
      />

      <section data-testid="supply-status" style={card}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center", marginBottom: SPACE.xs }}>
          <Badge tone={STATUS_TONE[entity.content_status]}>{st.status[entity.content_status]}</Badge>
          {!entity.active && <Badge tone="danger" dot={false}>{t("inactiveInBooking")}</Badge>}
          <span style={{ fontSize: TYPE.caption, color: K.muted }}>
            {t("factsLine", entity.applied_supply_version, published ? t("publishedV", published.content_version) : "", formatDateTime(entity.updated_at))}
          </span>
        </div>
        <div style={{ fontSize: TYPE.small, color: K.body }}>{st.hint[entity.content_status]}</div>
        {(canWrite || canReview) && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, marginTop: SPACE.sm }}>
            {canWrite && entity.active && (
              <Button size="sm" variant="secondary" onClick={() => setEditing(editBase ?? "new")}>
                {editBase ? t("editFrom", editBase.content_version) : t("writeText")}
              </Button>
            )}
            {canWrite && entity.active && (
              <Button size="sm" variant="ghost" onClick={() => setPending({ kind: "draft" })}
                      title={t("regenerateTitle")}>
                {t("regenerate")}
              </Button>
            )}
            {published && republishable && (
              <RepublishControl acts={acts} label={t("publishAgain", published.content_version)}
                onRepublish={() => setPending({ kind: "publish", version: published })} />
            )}
            <UnpublishControl acts={acts} status={entity.content_status} label={t("unpublish")}
              message={d.unpublish_refusal_message} onUnpublish={() => setPending({ kind: "unpublish" })} />
          </div>
        )}
        {acts.republish && published && republishBlockers && republishBlockers.length > 0 && (
          <div data-testid="supply-republish-blocked" title={t("whyNotAgain", published.content_version)}>
            <Blockers items={republishBlockers} />
          </div>
        )}
      </section>

      <ReviewPanel frame="page" title={draft ? t("draftToReviewV", draft.content_version) : t("draftToReview")}
        reasons={draft && <DraftReasons draft={draft} draftBlockers={draftBlockers} canPublish={canReview && acts.publish} blockersBox={blockersBox} />}
        evidence={evidenceOf(d, t)}
        decisions={draft && canReview && (mayReview || !acts.publish) && (
          <DraftDecisions acts={acts} draftBlockers={draftBlockers} blockersBox={blockersBox} mayReview={mayReview}
            message={d.publish_refusal_message} busy={queue.moving} onDecide={decide} />
        )}
        position={queue.position} onPrev={queue.onPrev}
        onNext={queue.onNext} busy={queue.moving} testId="supply-review">
        {!draft ? (
          <NoDraft status={entity.content_status} />
        ) : (
          <div data-testid="supply-draft" style={card}>
            <VersionMeta v={draft} />
            <VersionBody v={draft} media={media} />
            {d.diff.length > 0 && (
              <EvidenceTarget id={CHANGES_ID} name={t("changes")}>
                <details style={{ marginTop: SPACE.sm }} open>
                  <summary style={{ fontSize: TYPE.caption, fontWeight: 600, cursor: "pointer", color: K.ink }}>
                    {t("changesAgainst", d.diff_base_version != null ? `v${d.diff_base_version}` : t("firstVersion"))}
                  </summary>
                  <DiffView lines={d.diff} />
                </details>
              </EvidenceTarget>
            )}
            {/* AA-1407 PR 3: whoever may edit but not publish sends the draft for approval (its checks must pass) */}
            <div style={{ marginTop: SPACE.sm }}>
              <HandOver kind="supply" ids={{ entityId, versionId: draft.id }} mark={draft.sent_for_approval}
                problem={draft.send_problem} canSend={mayHandOver(mayWrite, canReview && acts.publish,
                  d.publish_refusal)} dirty={false} onDone={refresh} testId="supply-hand-over" />
            </div>
          </div>
        )}

        {published && (
          <Section title={t("whatBookingShows", published.content_version, entity.content_status === "published" ? "" : t("notServed"))}>
            <div data-testid="supply-published" style={card}>
              <VersionMeta v={published} />
              <VersionBody v={published} media={media} />
            </div>
          </Section>
        )}

        <EvidenceTarget id={PHOTOS_ID} name={t("photos")}>
          <Section title={t("photosCount", media.length)}>
            <PhotoGrid media={media} />
          </Section>
        </EvidenceTarget>

        <EvidenceTarget id={FACTS_ID} name={t("factsReadOnly")}>
          <Section title={t("factsReadOnly")}>
            <FactsTable facts={entity.facts} />
          </Section>
        </EvidenceTarget>
      </ReviewPanel>

      <Section title={t("history", d.versions.length)}>
        <History versions={d.versions} publishedId={entity.published_version_id} media={media} />
      </Section>

      {pending && (
        <ActionModal key={pending.kind + ("version" in pending ? pending.version.id : "")} pending={pending}
          entityId={entity.id} onClose={() => setPending(null)}
          onDone={done}
          onError={(msg) => toast.error(msg, 8000)} />
      )}
      {editing && (
        <EditModal key={editing === "new" ? "new" : editing.id} entityId={entity.id} base={editing === "new" ? null : editing}
          media={media} onClose={() => setEditing(null)}
          onSaved={(v) => { setEditing(null); toast.success(t("draftSaved", v.content_version)); refresh(); }} />
      )}
    </Shell>
  );
}

// ── layout bits ────────────────────────────────────────────────────────────────────────────────────────────────────

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <PageFrame>
      {children}
    </PageFrame>
  );
}

const card: React.CSSProperties = {
  background: K.card, border: `1px solid ${K.line}`, borderRadius: 10, padding: `${SPACE.md} ${SPACE.md}`, minWidth: 0,
};

const linkBtn: React.CSSProperties = {
  display: "inline-flex", alignItems: "center", gap: SPACE.xs, padding: `${SPACE.xs} ${SPACE.md}`, borderRadius: 999, fontSize: TYPE.caption,
  fontWeight: 600, color: K.accentDeep, border: `1px solid ${K.accentBorder}`, textDecoration: "none",
};

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section style={{ marginTop: SPACE.lg }}>
      <h2 style={{ fontSize: TYPE.caption, fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase", color: K.muted, margin: `0 0 ${SPACE.xs}` }}>{title}</h2>
      {children}
    </section>
  );
}

function VersionMeta({ v }: { v: Version }) {
  const t = useT(SC);
  const { formatDateTime } = useFormat();
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.xs, alignItems: "center", fontSize: TYPE.caption, color: K.muted, marginBottom: SPACE.sm }}>
      <Badge tone={VERSION_TONE[v.status]} dot={false}>{t("versionStatus", v.status)}</Badge>
      <span>{v.origin === "llm" ? t("writtenByModel") : t("editedBy", v.created_by ?? t("staff"))}</span>
      <span>{t("factsV", v.supply_version)}</span>
      <span>· {formatDateTime(v.created_at)}</span>
      {v.reviewed_by && <span>{t("reviewedBy", v.reviewed_by, formatDateTime(v.reviewed_at))}</span>}
    </div>
  );
}

function VersionBody({ v, media }: { v: Version; media: Media[] }) {
  const t = useT(SC);
  const sx = useSupplyText();
  const byId = new Map(media.map((m) => [m.media_id, m]));
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, fontSize: TYPE.small, color: K.body, minWidth: 0 }}>
      <p style={{ margin: 0, lineHeight: 1.6, overflowWrap: "anywhere" }}>{v.description}</p>
      {v.highlights.length > 0 && (
        <div>
          <div style={subhead}>{t("highlights")}</div>
          <ul style={list}>{v.highlights.map((h, i) => <li key={i}>{h}</li>)}</ul>
        </div>
      )}
      {v.good_to_know.length > 0 && (
        <div>
          <div style={subhead}>{t("goodToKnow")}</div>
          <ul style={list}>{v.good_to_know.map((h, i) => <li key={i}>{h}</li>)}</ul>
        </div>
      )}
      {v.photos.length > 0 && (
        <div>
          <div style={subhead}>{t("photosInVersion")}</div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm }}>
            {v.photos.map((p) => {
              const m = byId.get(p.media_id);
              const st = sx.photo(photoState(m));
              return (
                <figure key={p.media_id} style={{ margin: 0, width: 132, minWidth: 0 }}>
                  <Thumb m={m} />
                  <figcaption style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE.xs, overflowWrap: "anywhere" }}>
                    <span title={st.hint}><Badge tone={st.tone} dot={false}>{st.label}</Badge></span>
                    {p.caption && <div>{p.caption}</div>}
                  </figcaption>
                </figure>
              );
            })}
          </div>
        </div>
      )}
      {v.review_note && <div style={{ fontSize: TYPE.caption, color: K.muted }}>{t("reviewNote", v.review_note)}</div>}
    </div>
  );
}

const subhead: React.CSSProperties = { fontSize: TYPE.caption, fontWeight: 600, color: K.ink, marginBottom: SPACE["2xs"] };
const list: React.CSSProperties = { margin: 0, paddingLeft: SPACE.lg, lineHeight: 1.55, overflowWrap: "anywhere" };

function Thumb({ m, height = 88 }: { m?: Media; height?: number }) {
  const t = useT(SC);
  if (!m?.url_600) {
    return <div style={{ width: "100%", height, borderRadius: 6, background: K.line2, display: "flex", alignItems: "center", justifyContent: "center", fontSize: TYPE.caption, color: K.muted }}>{t("noCopy")}</div>;
  }
  // eslint-disable-next-line @next/next/no-img-element -- CIS CDN copy of a rights-cleared photo, fixed size
  return <img src={m.url_600} alt="" loading="lazy" style={{ width: "100%", height, objectFit: "cover", borderRadius: 6, display: "block", background: K.line2 }} />;
}

function Blockers({ items }: { items: string[] }) {
  const t = useT(SC);
  if (items.length === 0) {
    return <div style={{ marginTop: SPACE.sm, fontSize: TYPE.caption, color: K.success }}>{t("readyToPublish")}</div>;
  }
  return (
    <div data-testid="supply-blockers" style={{ marginTop: SPACE.sm, fontSize: TYPE.caption, background: K.amberSoft, color: K.ink, borderRadius: 8, padding: `${SPACE.sm} ${SPACE.sm}` }}>
      <b>{t("publishRefused")}</b>
      <ul style={{ margin: `${SPACE.xs} 0 0`, paddingLeft: SPACE.lg }}>{items.map((b, i) => <li key={i}>{b}</li>)}</ul>
    </div>
  );
}

function DiffView({ lines }: { lines: string[] }) {
  return (
    <pre data-testid="supply-diff" style={{ margin: `${SPACE.xs} 0 0`, fontFamily: mono, fontSize: TYPE.caption, lineHeight: 1.5, background: K.bg, border: `1px solid ${K.line}`, borderRadius: 8, padding: `${SPACE.sm} ${SPACE.sm}`, whiteSpace: "pre-wrap", wordBreak: "break-word", maxHeight: 320, overflow: "auto" }}>
      {lines.map((l, i) => {
        const add = l.startsWith("+") && !l.startsWith("+++");
        const del = l.startsWith("-") && !l.startsWith("---");
        return (
          <div key={i} style={{ background: add ? K.successSoft : del ? K.dangerSoft : "transparent", color: add ? K.success : del ? K.danger : l.startsWith("@@") ? K.muted : K.body }}>
            {l || " "}
          </div>
        );
      })}
    </pre>
  );
}

function PhotoGrid({ media }: { media: Media[] }) {
  const t = useT(SC);
  const sx = useSupplyText();
  const { formatDateTime } = useFormat();
  if (media.length === 0) return <div style={{ ...card, fontSize: TYPE.small, color: K.muted }}>{t("noPhoto")}</div>;
  return (
    <div data-testid="supply-photos" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))", gap: SPACE.sm }}>
      {media.map((m) => {
        const st = sx.photo(photoState(m));
        return (
          <div key={m.media_id} data-photo-state={photoState(m)} style={{ ...card, padding: SPACE.sm }}>
            <Thumb m={m} />
            <div style={{ marginTop: SPACE.xs }} title={st.hint}><Badge tone={st.tone} dot={false}>{st.label}</Badge></div>
            <div style={{ fontSize: TYPE.caption, color: K.muted, marginTop: SPACE.xs, overflowWrap: "anywhere" }}>
              {m.width && m.height ? `${m.width}×${m.height}` : t("sizeUnknown")}{m.copied_at ? t("copiedAt", formatDateTime(m.copied_at)) : ""}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function FactsTable({ facts }: { facts: Record<string, unknown> }) {
  const t = useT(SC);
  const rows = factRows(facts);
  if (rows.length === 0) return <div style={{ ...card, fontSize: TYPE.small, color: K.muted }}>{t("noFacts")}</div>;
  return (
    <div style={{ ...card, display: "grid", gridTemplateColumns: "minmax(0, 180px) minmax(0, 1fr)", gap: `${SPACE.xs} ${SPACE.md}`, fontSize: TYPE.small }}>
      {rows.map(([k, v]) => (
        <div key={k} style={{ display: "contents" }}>
          <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.muted, overflowWrap: "anywhere" }}>{k}</span>
          <span style={{ color: K.body, overflowWrap: "anywhere" }}>{factText(v)}</span>
        </div>
      ))}
    </div>
  );
}

function History({ versions, publishedId, media }: { versions: Version[]; publishedId: string | null; media: Media[] }) {
  const t = useT(SC);
  const { formatDateTime } = useFormat();
  const [open, setOpen] = useState<string | null>(null);
  if (versions.length === 0) return <div style={{ ...card, fontSize: TYPE.small, color: K.muted }}>{t("noVersion")}</div>;
  return (
    <div data-testid="supply-history" style={{ ...card, padding: 0 }}>
      {versions.map((v, i) => (
        <div key={v.id} style={{ borderTop: i ? `1px solid ${K.line}` : "none", padding: `${SPACE.sm} ${SPACE.md}` }}>
          <Pressable onClick={() => setOpen(open === v.id ? null : v.id)} aria-expanded={open === v.id}
                  style={{ display: "flex", flexWrap: "wrap", gap: SPACE.sm, alignItems: "center", fontSize: TYPE.small, color: K.ink }}>
            <b>v{v.content_version}</b>
            <Badge tone={VERSION_TONE[v.status]} dot={false}>{t("versionStatus", v.status)}</Badge>
            {v.id === publishedId && <Badge tone="success" dot={false}>{t("publishedBadge")}</Badge>}
            <span style={{ color: K.muted, fontSize: TYPE.caption }}>
              {t("historyLine", v.origin === "llm" ? t("model") : v.created_by ?? t("staff"), v.supply_version, formatDateTime(v.created_at))}
              {v.reviewed_by ? t("reviewedByShort", v.reviewed_by) : ""}
            </span>
          </Pressable>
          {open === v.id && (
            <div style={{ marginTop: SPACE.sm }}><VersionBody v={v} media={media} /></div>
          )}
        </div>
      ))}
    </div>
  );
}

// ── actions ────────────────────────────────────────────────────────────────────────────────────────────────────────

// Message keys (messages.ts) of each confirmation.
const ACTION_COPY = {
  publish: { title: "publishTitle", confirm: "publish", body: "publishBody", done: "donePublish" },
  reject: { title: "rejectTitle", confirm: "reject", body: "rejectBody", done: "doneReject" },
  unpublish: { title: "unpublishTitle", confirm: "unpublish", body: "unpublishBody", done: "doneUnpublish" },
  draft: { title: "draftTitle", confirm: "draftConfirm", body: "draftBody", done: "doneDraft" },
} as const;

function ActionModal({ pending, entityId, onClose, onDone, onError }: {
  pending: NonNullable<Pending>; entityId: string; onClose: () => void; onDone: (msg: string) => void; onError: (msg: string) => void;
}) {
  const t = useT(SC);
  const sx = useSupplyText();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const copy = ACTION_COPY[pending.kind];
  const withNote = pending.kind === "publish" || pending.kind === "reject";
  const id = encodeURIComponent(entityId);

  const run = async () => {
    setBusy(true);
    setError(null);
    const path = pending.kind === "publish" || pending.kind === "reject"
      ? `/${id}/versions/${encodeURIComponent(pending.version.id)}/${pending.kind}`
      : `/${id}/${pending.kind}`;
    const r = await supplyCall<unknown>("POST", path, withNote ? { note: note.trim() || null } : undefined, adminHeaders(), sx.words);
    setBusy(false);
    if (!r.ok) { setError(r.message); onError(r.message); return; }
    onDone(t(copy.done));
  };

  const { ifClean, unsavedDialog } = useUnsavedClose(!!note.trim(), { saving: busy });
  const close = () => { if (!busy) ifClean(onClose); };

  return (
    <Modal open onClose={close} title={t(copy.title)} width={500}
      footer={
        <>
          <Button variant="ghost" onClick={close} disabled={busy}>{t("cancel")}</Button>
          <span data-testid={`supply-confirm-${pending.kind}`}>
            <Button variant={pending.kind === "reject" || pending.kind === "unpublish" ? "danger" : "primary"} onClick={() => void run()} disabled={busy}>
              {busy ? t("working") : t(copy.confirm)}
            </Button>
          </span>
        </>
      }>
      <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, fontSize: TYPE.small, color: K.body }}>
        <div>{t(copy.body)}</div>
        {withNote && (
          <label style={{ display: "flex", flexDirection: "column", gap: SPACE.xs, fontSize: TYPE.caption, color: K.muted }}>
            {t("noteLabel")}
            <Textarea value={note} maxLength={1000} rows={3} onChange={(e) => setNote(e.target.value)} style={field} />
          </label>
        )}
        {error && <div role="alert" style={{ color: K.danger, fontSize: TYPE.small }}>{error}</div>}
        {unsavedDialog}
      </div>
    </Modal>
  );
}

const field: React.CSSProperties = {
  width: "100%", boxSizing: "border-box", fontSize: TYPE.small, lineHeight: 1.5, background: K.card, color: K.ink,
  border: `1px solid ${K.line}`, borderRadius: 8, padding: `${SPACE.sm} ${SPACE.sm}`, fontFamily: "inherit", resize: "vertical",
};

function EditModal({ entityId, base, media, onClose, onSaved }: {
  entityId: string; base: Version | null; media: Media[]; onClose: () => void; onSaved: (v: Version) => void;
}) {
  const t = useT(SC);
  const sx = useSupplyText();
  const [start] = useState<EditForm>(() => formFrom(base));
  const [form, setForm] = useState<EditForm>(start);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const problems = formProblems(form, sx.words);
  const set = (patch: Partial<EditForm>) => setForm((f) => ({ ...f, ...patch }));
  const togglePhoto = (id: string) =>
    set({ photoIds: form.photoIds.includes(id) ? form.photoIds.filter((x) => x !== id) : [...form.photoIds, id] });

  const save = async () => {
    if (problems.length) return;
    setBusy(true);
    setError(null);
    const r = await supplyCall<Version>("POST", `/${encodeURIComponent(entityId)}/versions`, versionBody(form, base), adminHeaders(), sx.words);
    setBusy(false);
    if (!r.ok) { setError(r.message); return; }
    onSaved(r.body);
  };

  const { ifClean, unsavedDialog } = useUnsavedClose(draftChanged(form, start), { saving: busy });
  const close = () => { if (!busy) ifClean(onClose); };

  return (
    <Modal open onClose={close} width={640}
      title={base ? t("newVersionFrom", base.content_version) : t("writeText")}
      footer={
        <>
          <Button variant="ghost" onClick={close} disabled={busy}>{t("cancel")}</Button>
          <span data-testid="supply-edit-save">
            <Button variant="primary" onClick={() => void save()} disabled={busy || problems.length > 0}>{busy ? t("saving") : t("saveDraft")}</Button>
          </span>
        </>
      }>
      <form data-testid="supply-edit" onSubmit={(e) => { e.preventDefault(); void save(); }} style={{ display: "flex", flexDirection: "column", gap: SPACE.md, fontSize: TYPE.small }}>
        <div style={{ color: K.muted }}>{t("editIntro")}</div>
        <label style={lbl}>{t("description", form.description.trim().length, MAX_DESCRIPTION_CHARS)}
          <Textarea value={form.description} rows={6} maxLength={MAX_DESCRIPTION_CHARS + 200} onChange={(e) => set({ description: e.target.value })} style={field} />
        </label>
        <label style={lbl}>{t("highlightsLabel")}
          <Textarea value={form.highlights} rows={4} onChange={(e) => set({ highlights: e.target.value })} style={field} />
        </label>
        <label style={lbl}>{t("goodToKnowLabel")}
          <Textarea value={form.goodToKnow} rows={3} onChange={(e) => set({ goodToKnow: e.target.value })} style={field} />
        </label>
        {media.length > 0 && (
          <fieldset style={{ border: `1px solid ${K.line}`, borderRadius: 8, padding: `${SPACE.sm} ${SPACE.sm}`, margin: 0, minWidth: 0 }}>
            <legend style={{ fontSize: TYPE.caption, color: K.muted, padding: `0 ${SPACE.xs}` }}>{t("photosLegend")}</legend>
            <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xs }}>
              {media.map((m) => {
                const st = sx.photo(photoState(m));
                return (
                  <label key={m.media_id} style={{ display: "flex", gap: SPACE.sm, alignItems: "center", minWidth: 0 }}>
                    <Checkbox checked={form.photoIds.includes(m.media_id)} onChange={() => togglePhoto(m.media_id)} />
                    <span style={{ width: 56, flexShrink: 0 }}><Thumb m={m} height={40} /></span>
                    <Badge tone={st.tone} dot={false}>{st.label}</Badge>
                    <span style={{ fontFamily: mono, fontSize: TYPE.caption, color: K.muted, overflowWrap: "anywhere", minWidth: 0 }}>{m.media_id.slice(0, 8)}</span>
                  </label>
                );
              })}
            </div>
          </fieldset>
        )}
        {problems.length > 0 && <ul style={{ margin: 0, paddingLeft: SPACE.lg, color: K.amber }}>{problems.map((p, i) => <li key={i}>{p}</li>)}</ul>}
        {error && <div role="alert" style={{ color: K.danger }}>{error}</div>}
      </form>
      {unsavedDialog}
    </Modal>
  );
}

const lbl: React.CSSProperties = { display: "flex", flexDirection: "column", gap: SPACE.xs, color: K.ink, fontWeight: 600, fontSize: TYPE.caption };
